# The central QA service: one service for every project's QA view

## Executive summary

**Mode:** orchestrator

**Goal:** Build the QA service of [FWADR-048](../../dev_framework/adrs/fwadr-048-central-qa-service.md), specified in [`qa-service.md`](../../dev_framework/qa-service.md), under `qa_service/` in this repo, with mossfilms as its first project.

**Scope:**
- Host routing, sign-in, the per-project store
- The board shape of `qa-view-build.md`: read-only, then notes and presses
- The bubble, harness runs, the Release Manager
- Install files (unit, settings example, front-door snippet) and a README

**Out of scope:**
- Installing or changing anything on a server (the Template Developer, on the user's word)
- Any change in a project's repo (each project's own tickets)
- The bubble on a dev slot; secrets encrypted at rest; a page to manage users

**Success criteria:**
- Every W-item `done`: merged to `main` with its tests green
- The Template Developer has installed it on the dev server and the user has pressed "QA complete" on a real mossfilms ticket through it

## How this plan runs in the template repo

- **Done means merged with tests green.** There is no dev deploy of this repo and no QA view for it. The live check on the dev server is the Template Developer's step, reported here under Notes.
- **The gate is `python3 -m unittest discover -s qa_service/tests`,** run by the Executor and again by the Reviewer. W-E2 adds the same as CI.
- **The Orchestrator merges** its PRs on GitHub once the Reviewer ships, as `session-policy.md` says. The user is not asked to merge each one.
- **Status changes ride in the W-item's own PR.** No plan-only push to `main`.
- **Not the Orchestrator's:** `docs/dev_framework/`, `.claude/hooks/`, `paperclip/`, `scripts/`, the ADR and the specification. A W-item that finds the specification wrong stops and says so to the Template Developer.
- **No secret, password, token or server address** in the repo, a fixture or a log. `paperclip-feedback/` is never committed.

| W-id | Title | Effort | Markers | Status | Branch | Blocked by |
|------|-------|--------|---------|--------|--------|------------|
| W-A1 | [What carries over from ThankMu's view, and the layout](w-a1.md) | S | 🔍 | done | w-a1/thankmu-carryover-layout | — |
| W-A2 | [The service's frame: routing, registration, sign-in, store](w-a2.md) | M | ⚠️ | in_progress | w-a2/service-frame | W-A1 |
| W-B1 | [The view, read-only](w-b1.md) | M | — | pending | — | W-A2 |
| W-B2 | [Notes and the presses](w-b2.md) | L | ⚠️ | pending | — | W-B1 |
| W-B3 | [Where a pressed ticket is, and three things from ThankMu's view](w-b3.md) | M | — | pending | — | W-B2 |
| W-C1 | [The bubble](w-c1.md) | S | — | pending | — | W-B1 |
| W-D1 | [Harness runs](w-d1.md) | M | — | pending | — | W-A2 |
| W-E1 | [Install files and the README](w-e1.md) | S | — | pending | — | W-A2 |
| W-E2 | [CI for `qa_service/`](w-e2.md) | XS | — | pending | — | W-A2 |
| W-F1 | [The Release Manager](w-f1.md) | L | ⚠️ | pending | — | W-D1 |
| W-G1 | [A second project with no code of its own](w-g1.md) | S | — | pending | — | W-B2, W-F1 |

## Notes

### W-A2 — 2026-12-03
Claimed by Orchestrator.

### W-A1 — 2026-12-03
Claimed by Orchestrator; run as a spike by the Orchestrator itself. Result: `qa_service/README.md`.

### W-B3 — 2026-12-03
Released by the user ("yes include them"); the items are in `qa-view-build.md` section 3.
