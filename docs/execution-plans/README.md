# Execution plans

This directory holds the work plans the Orchestrator executes against. Each plan is a self-contained **folder** covering one phase or initiative.

## Plan structure

A plan is a folder under `docs/execution-plans/` containing three artifact types:

```
docs/execution-plans/
  README.md                # this file — framework spec
  exec-<slug>/             # one folder per active or archived plan
    plan.md                # the index — runtime state surface
    w-a1.md                # W-item SOW (one file per W-item)
    w-a1.log.md            # Working log (lazy — created when Developer claims; FWADR-018)
    w-a2.md
    claims.md              # Integration claims (open + resolved)
```

Naming:
- Folder: `exec-<slug>/` (e.g. `exec-phase-1/`).
- Index: always `plan.md`.
- W-item files: `w-<id-lowercase>.md` (e.g. `w-a1.md`, `w-b3.md`).
- Working log files: `w-<id-lowercase>.log.md` (e.g. `w-a1.log.md`) — lazy; created at the Developer's first append after claiming an item (Developer mode only; FWADR-018).
- Claims file: always `claims.md` (created lazily — first claim filing creates it).

Introduced by [FWADR-017](../dev_framework/adrs/fwadr-017-plan-folder-restructure.md). The folder shape separates runtime state (the index) from static SOW (W-item files) so that Status appears in exactly one place.

### Soft migration (plans that predate FWADR-017)

Plans drafted before FWADR-017 are single-file at `docs/execution-plans/<plan>.md` (e.g. `exec-phase-1.md`). These continue to work — the Orchestrator detects format in STEP 0 PRELUDE before any reconciliation runs:

- `docs/execution-plans/<plan>/plan.md` exists → **new format**. Read `plan.md` for ledger; read W-item files on demand; read `claims.md` for claims.
- `docs/execution-plans/<plan>.md` exists (and no folder of the same name) → **old format**. Read as before — single file with summary table + per-W-item sections + inline Integration claims (FWADR-016 inline shape).

Both formats coexist during transition. New plans drafted after FWADR-017 use the folder structure by default. Strategists migrate existing plans on a schedule that suits the project; the framework does not force migration.

## Archival

Closing a plan moves the entire folder to `docs/archive/`:

```
mv docs/execution-plans/exec-phase-1 docs/archive/
```

Single move; all artifacts preserved. The folder structure inside `docs/archive/` is identical to `docs/execution-plans/`. Single-file plans archived under the old format remain valid in `docs/archive/` as standalone files — soft migration applies to archives too.

After moving:
1. Add a one-line summary to `docs/archive/README.md`.
2. Remove from CLAUDE.md's active-plan pointer if it named this plan.

**Closed plans are never in the session-start reading list.** This is how context stays manageable — see `docs/dev_framework/context-management.md`.

## Size limits

- **Index (`plan.md`)** — under **150 lines / 15 W-items**. Larger initiatives split into focused sub-plans by stream or theme.
- **W-item file** — under **200 lines**. If a W-item file is growing past 200 lines, the work item itself is too big — split it into multiple W-items.
- **Working log file (`w-<id>.log.md`)** — **no limit**. Chronological growth is expected during active QA cycles; the discipline is "log signal, not noise" rather than a line cap. See §"Working log files" for what's worth logging.

These bounds keep each artifact readable within a session's context budget. Per-dispatch reads stay scoped to the W-item the agent is working on, not the full phase. The working log is exempt because it is read only by the Developer that owns the item — it is not on the Refactor Developer or Strategist surface.

## The index (`plan.md`)

The index is the runtime ledger. The top of the file orients a reader; the rest tracks state.

**Top of file (plan-level, set at draft, rarely revised):**

- An H1 plan title — a phrase a fresh reader understands without context, not the folder slug.
- An **Executive summary** section — Goal, Scope, Out of scope, Success criteria.

**Below that (runtime, mutable):**

- A summary table — one row per W-item.
- A pointer to `claims.md` if the plan has any claims.
- An optional Notes section — runtime event log, per W-item.

### Plan title and executive summary

The first two sections orient any agent or human opening the plan: what is this phase trying to accomplish, what's intentionally not in it, when does it close.

```markdown
# Phase 1: Auth and tenancy foundation

## Executive summary

**Mode:** orchestrator

**Goal:** Establish multi-tenant auth and per-tenant data isolation as the substrate every later feature depends on.

**Scope:**
- Email + OAuth login
- Tenant model with row-level isolation
- Session management

**Out of scope:**
- SSO / SAML (deferred to Phase 3)
- Tenant-level RBAC (Phase 2)

**Success criteria:**
- All W-items `done` and merged to `main`
- Phase-exit QA against `{{sub}}.dev.{{website}}.com` green
- User approves the release in the QA view on dev
```

The Strategist writes these at plan-draft time. They are not runtime ledger fields — phase pivots may revise them; routine W-item progress does not.

#### Mode field (Strategist recommendation, advisory not binding)

`Mode` is the Strategist's recommended execution style for the plan. Allowed values:

- **`orchestrator`** — drafted with Orchestrator dispatch in mind (FWADR-013 sequential or FWADR-016 batch via Executor / QA / Refactor Developer peer subagents).
- **`developer`** — drafted with Developer mode in mind (FWADR-018 hands-on, user-invoked; the Developer merges its own PR, the user does the QA on dev, then a spawned Refactor Developer subagent).
- **absent** — no recommendation expressed.

**The field is advisory** ([FWADR-018](../dev_framework/adrs/fwadr-018-developer-role.md) §"Mode field is advisory"). Either mode can claim any `pending` item on any plan. The Strategist's recommendation is a hint about expected execution style, not a lock — items lock into a mode at claim time: the claim flip and its Notes line say which mode holds the item. Per-item collision is enforced by the claim; no plan-level lock is needed.

When a session is invoked against a plan whose explicit `Mode` recommendation differs from the session's role — e.g., Developer invoked against `Mode: orchestrator` — the bootstrap **prompts the user to confirm**: "this plan's recommended Mode is X; proceed in Y mode anyway?" Confirm → proceed. Cancel → user may want to re-invoke the recommended role. Absent `Mode` is treated as no recommendation, and the session proceeds without prompt.

Mixed-mode phases are allowed. Some items can be Orchestrator-driven, others Developer-driven, in the same plan. The cost is **historical asymmetry within the phase** — early items shipped via Orchestrator have no Implementation log; later items shipped via Developer do. That's tolerable, not load-bearing.

When claiming an item, record the claim in the plan's Notes section — `"W-A1 — claimed by Developer YYYY-MM-DD"` — so a fresh session opening the plan has unambiguous attribution for in-flight items even before any Status flip beyond `in_progress`.

### Summary table

```markdown
| W-id | Title | Effort | Markers | Status | Branch | Blocked by |
|------|-------|--------|---------|--------|--------|------------|
| W-A1 | [Auth alignment](w-a1.md) | S | ⚠️ | done | w-a1/auth | — |
| W-A2 | [Task claim](w-a2.md) | M | ⚠️ | held | w-a2/task-claim | W-A1 |
| W-A3 | [Webhook retry](w-a3.md) | S | — | pending | — | W-A2 |
| W-B1 | [Account profile](w-b1.md) | S | — | pending | — | — |
```

The Title cell links to the W-item file. Dispatch-relevant fields (Effort, Markers, Status, Branch, Blocked by) sit on the index only. Branch is populated when Status becomes `in_progress`. `Blocked by` lists the W-ids that must reach `done` or `shipped` before this item is eligible to claim — Strategist authors at draft time, `—` when none. The dependency graph (used for critical-path ordering and for Parallel Developer's non-competing scan) is derived from this column on the index, not from a field on the W-item file.

### Claims pointer

When the plan has any claims, the index links to `claims.md`:

```markdown
**Integration claims:** [`claims.md`](claims.md) — open: 2, resolved: 5
```

The pointer is added by whichever agent files the first claim (Integrator-QA) and updated by the Strategist as dispositions move claims between Open and Resolved.

### Notes (optional)

Below the summary table, the index may include a free-form Notes section for runtime events that don't fit a table cell:

```markdown
## Notes

### W-A2 — 2026-04-25
Stumped on auth refresh: token rotation contract unclear. User clarified rotation window; sharpened brief dispatched.
```

Notes capture stumped reasons + resolution, doc-conflicts and dropped refactor changes, lessons-learned highlights worth keeping past the merge commit. One paragraph per event max — not a diary.

### Index fields

| Field | Purpose | Owner |
|-------|---------|-------|
| **W-id** | Unique within the plan. Format: `W-<stream><number>` (e.g. W-A1, W-B3). **Stream letters group items by code-path area.** Items in the same stream MAY share files; items in different streams are assumed non-competing for parallel claim (Parallel Developer's non-competing scan relies on this). Strategists name items consistently with the convention. The convention is enforced by Strategist discipline, not mechanically — cross-stream shared-infra exceptions (rare; e.g., two items in different streams both bumping `package.json`) surface as merge conflicts at integration, not silent corruption; the user catches them in the loop. | Strategist |
| **Title** | Short title — cell links to the W-item file. | Strategist |
| **Effort** | XS / S / M / L / XL — drives the tiered execution pattern in `session-policy.md`. | Strategist |
| **Markers** | ⚠️ architectural/irreversible (bumps retry cap to 3). 🔍 spike/research (Orchestrator runs directly, 2h max); also applies to branch-topology work that cannot run inside a worktree. Combine with ⚠️ when destructive. 🧪 the practical QA must run the feature live; "nothing to run" is not an accepted return. | Strategist |
| **Status** | One of `pending` / `in_progress` / `merged` / `held` / `blocked` / `done` / `shipped`. Multi-writer — see transition table below. | Orchestrator (most), Integrator-QA (`in_progress → held`), Strategist (`held → in_progress / blocked`), Developer (Developer-mode items) |
| **Branch** | `w-<id>/<slug>` — populated when Status becomes `in_progress`. | Orchestrator |
| **Blocked by** | Comma-separated W-ids that must reach `done` or `shipped` before this item is eligible to claim. `—` if none. Forms the dependency graph; both critical-path ordering and Parallel Developer's non-competing scan read from this column. | Strategist |

## W-item files

Each W-item is its own file in the plan folder, `w-<id-lowercase>.md`. The H1 is just the W-id (e.g. `# W-A1`). Title lives on the index table only — no duplication.

Each W-item file has at most 200 lines, a YAML frontmatter block at the top, and prose sections below.

```markdown
---
parallel-safe: false
touches:
  - src/foo.ts
  - src/bar.ts
references:
  - path: src/legacy/foo.py
    lines: "120-280"
    purpose: auth middleware pattern
---

# W-A1

## High level

**What:** One sentence describing what this item produces.

**Acceptance criteria:**
- [ ] Criterion 1
- [ ] Criterion 2

## Contingencies

Pre-planned fallbacks, known edge cases, "if X happens, do Y" guidance. Optional — write `(none)` when nothing applies.

## Implementation log

Appended by the Developer before the item's PR, landing with the merge (`in_progress → merged`; Developer mode only in v1; FWADR-018). Absent until then — the section header does not appear on a W-item file at draft. The Developer drafts it by reading the W-item's working log file (see §"Working log files" below) alongside the diff — the Implementation log is the curated retrospective; the working log is the chronological record.

**Approach:** One paragraph on how the work was actually done.

**Key decisions:**
- Decision 1 — why
- Decision 2 — why

**Pivots:**
- What was tried first, why it didn't work, what replaced it (or `none`).

**Surprises:**
- Anything the work uncovered that future readers should know (or `none`).

**Followups / loose ends:**
- Anything intentionally deferred (or `none`).
```

An item is built behind a feature flag unless its frontmatter says `flag: none` (optional; default: flagged). The Strategist sets it, never the builder.

When `parallel-safe: true`, the frontmatter MUST also include a `parallel-safe-considered:` list naming the shared surfaces the Strategist evaluated (see §"Parallel-safe field" below). Omit the field entirely when `parallel-safe: false`.

Introduced by [FWADR-020](../dev_framework/adrs/fwadr-020-yaml-frontmatter-w-items.md). The frontmatter is the structural-metadata surface; the body is prose. Tools that consume the metadata (the Refactor Developer's `scripts/check-touches.sh` mechanical scope check, the Orchestrator's batch-mode collision evaluation) read frontmatter without loading the full body. Pre-FWADR-020 plans use the prior `## Execution notes` prose shape — both formats coexist during transition.

**No Status field on the W-item file.** Status lives only on the index. The W-item file is the static SOW; the index is the runtime ledger. This is the single-source rule introduced by FWADR-017 — there is no second place for Status to drift to. FWADR-020 preserves this: the frontmatter carries structural metadata only (`parallel-safe`, `touches`, `references`, `flag`), never `status`.

**What is NOT in the W-item file (frontmatter or body) and why:**

- `status` — index-only, per FWADR-017's drift-bait elimination.
- `effort` / `markers` — index summary-table columns; the Orchestrator reads them at-a-glance there.
- `blocked-by` — index `Blocked by` column, per FWADR-017 §"Single-source dependency data".
- `id` / `title` — H1, filename, and the index summary table all carry these; frontmatter duplication earns nothing.

The Implementation log is the one section that gets appended after draft, once, landing with the merge (`in_progress → merged`). It is append-only (not mutated after merge) and therefore does not reintroduce drift bait — see FWADR-018.

### W-item file fields

| Field | Location | Purpose |
|-------|----------|---------|
| **parallel-safe** | Frontmatter | `true` = eligible for **Orchestrator batch-mode dispatch** (FWADR-016). `false` = per-task peer chain (FWADR-013). Owned by the Strategist; set at plan time. Default: `false`. **Does not gate Parallel Developer** (FWADR-018) — Parallel Dev relies on the stream-letter convention on the index instead. See §"Parallel-safe field" below. |
| **parallel-safe-considered** | Frontmatter | Required when `parallel-safe: true`; list of shared-surface factors the Strategist evaluated (e.g., `package.json bumps`, `shared route registry`, `migration ordering`, `test fixtures`, `refactor-of-a-callee`). Forces the judgment to be recorded rather than mechanized. Omit the field when `parallel-safe: false`. |
| **flag** | Frontmatter | Optional. `flag: none` = the item is built with no feature flag (a fix to a feature that is already live, CI, infrastructure; [`coding-standards.md`](../dev_framework/coding-standards.md) §"Feature flags"). Absent = flagged: on in dev, off in production, removed by the refactor pass. Owned by the Strategist; the builder never decides it. |
| **touches** | Frontmatter | List of file paths the item will modify. Executor uses this as the scope boundary; the Refactor Developer runs `scripts/check-touches.sh` against this list to mechanically verify the diff stayed in scope (FWADR-020). |
| **user-directed-deviation** | Body section | **Present only when the user's instruction knowingly conflicts with an existing ADR** ([FWADR-027](../dev_framework/adrs/fwadr-027-living-architecture.md)). Names the ADR, quotes the instruction, dates it. Load-bearing: the Refactor Developer and Integrator-QA are fresh subagents that **cannot see the conversation**, so without this field a user-ordered deviation is indistinguishable from an accidental one and gets "fixed" back to the ADR — reversing the user's order. See §"User-directed deviations" below. |
| **references** | Frontmatter | Optional list of read-only orientation entries. Each: `path` (required), `lines` (optional, e.g. `"120-280"`), `purpose` (optional, short string). Intended for port / migration / refactor work where pre-existing structure must be understood. Modifying a References file is scope creep. |
| **What** | Body §High level | One sentence — what artifact does this item produce? |
| **Acceptance** | Body §High level | Checkboxes. All must be green before the item is `done`. |
| **Contingencies** | Body §Contingencies | Pre-planned fallbacks and edge cases. Strategist-authored at draft time. |
| **Implementation log** | Body §Implementation log (post-completion) | Appended by the Developer before the item's PR, landing with the merge (`in_progress → merged`). Captures approach, key decisions, pivots, surprises, followups. Distilled from the W-item's working log file (see §"Working log files") alongside the diff — the curated retrospective; the working log is the chronological record. Developer mode only in v1 (FWADR-018). |

## Working log files

Each Developer-claimed W-item gets its own working log file in the plan folder, `w-<id-lowercase>.log.md`. Freeform chronological scratchpad the Developer appends to throughout `in_progress` and `merged` (build, the user's QA on dev, the refactor pass). Survives `/compact` so a post-compact session can re-establish working context cheaply by reading the log instead of re-deriving it from session memory that was just summarized away.

Defined in [FWADR-018](../dev_framework/adrs/fwadr-018-developer-role.md) §"Working log and phase discipline". Developer mode only — Orchestrator-mode dispatch does not produce working logs (Executor subagents are stateless and per-task; their working memory dies with the dispatch).

### User-directed deviations

When the user instructs something that conflicts with an accepted ADR, the deviation is **recorded on the W-item, not argued with**. Add this section to the W-item file body before the item merges:

```markdown
## User-directed deviation

- **Conflicts with:** FWADR-014 §"Resolution chain"
- **Instruction:** "just resolve it from .env, forget the sibling lookup" — user, 2026-07-31
- **Status:** ADR reconciliation pending | ADR rewritten (see commit <sha>)
```

**Why this exists.** The Refactor Developer and Integrator-QA are fresh subagents. They read the diff, the W-item file, the canonical docs, and `coding-standards.md` — **never the conversation**. A user-ordered deviation and a careless one look identical to them, so without this field the refactor pass can only read it as canonical misalignment and "fix" the code back to the ADR, which quietly reverses the user's order. With it, the pass reports a `doc-conflict` and leaves the code alone. That is the failure [FWADR-027](../dev_framework/adrs/fwadr-027-living-architecture.md) fixes, and this field is the mechanism.

**Who writes it.** Whoever is holding the user's instruction at the time — the Developer in Developer mode, the Strategist when amending a plan. Write it **when the instruction is given**, not after the refactor pass.

**It is not a permission slip.** The section records that a conflict exists and is intentional; it does not settle it. The ADR still gets reconciled — rewritten to match, or escalated to the user — per [`developer.md`](../dev_framework/developer.md) §"ADR conflict: reconcile, don't revert". `Status:` on the section is how a reader knows which.

### Lifecycle

- **Lazy creation.** Created at the `pending → in_progress` claim — Developer's first append creates the file. W-items that never reach `in_progress` have no log file.
- **Appended throughout `in_progress` and `merged`.** Build decisions, dead ends, the self-test, user-reported QA issues, fix-forward PRs, retest outcomes. Chronological. The QA back-and-forth (change-this-not-that, scope creep, refinement) lives here verbatim.
- **Distilled at the merge (`in_progress → merged`).** Developer reads the working log alongside the diff and writes the Implementation log on the W-item file (structured retrospective: approach, key decisions, pivots, surprises, followups), committed on the feature branch before its PR. The working log file itself **persists** in the plan folder; it is not deleted. The Implementation log is the curated retrospective; the working log is the honest chronological record.
- **Archives with the plan.** When the plan folder moves to `docs/archive/`, the log files move with it.

### Format

Freeform markdown. Suggested layout — timestamped session blocks with short prose underneath:

```markdown
# W-A1 working log

## 2026-05-02 14:30 — claimed, scoping
Decided to use FooStore pattern instead of subclassing BarStore. Reason:
matches the rest of the auth surface; subclass would be one-off.

## 2026-05-02 15:10 — first attempt failed
Tried passing the session through as a closure; ran into the test harness'
`expectFn` race. Pivot: pull session out of the request context at handler
entry instead.

## 2026-05-02 16:45 — merged, ready for QA
Feature builds behind `new_header`. `npm test` green, ran it and saw it
work. PR 14 merged; dev runs the merge commit. User to take it on dev.

## 2026-05-02 17:05 — QA round 1
User: "header doesn't show on /settings". Fixed forward in PR 15 —
middleware was scoped to /auth only. Retest on dev passing.

## 2026-05-02 17:30 — QA round 2 (scope creep, accepted)
User wants the header to also collapse on mobile. Adding to scope per user
direction; not a separate W-item. PR 16.

## 2026-05-02 18:00 — QA complete
User confirms everything works on dev. Refactor pass next.
```

The timestamp + short prose pattern is suggested, not required. The discipline that matters: **append something at every meaningful state change** — at claim, at design decisions, at dead ends, at the merge ("merged, ready for QA"), at each QA round, at QA complete, at the refactor pass's return. The agent's working memory after `/compact` is whatever it can re-read here.

### What's worth logging

- Decisions and the reason (why this library, why this approach).
- Dead ends — what didn't work and why.
- Fixes applied during the QA loop, with the fix-forward PR and a one-line note on what triggered each fix.
- Retest outcomes (user-confirmed pass / new issue surfaced).
- Phase-transition markers ("merged, ready for QA," "QA complete," "refactor done") — these are the anchors the Developer reads to infer phase after `/compact`.
- Anything the Developer would want to recover after `/compact` — context that would be expensive to re-derive.

### What's NOT worth logging

- Verbose narration of every file read or test run.
- Tool-call output already visible in the diff.
- Routine work (`wrote test, made it pass`) without a decision attached.

### Size

**No hard size limit.** The W-item file's 200-line limit (see §"Size limits") does not apply to log files — chronological growth is expected. Long QA cycles produce long logs; that's the point. Even so, the discipline is "log signal, not noise" — verbose narration bloats the file without earning context.

### Who reads it

- The Developer that owns the W-item — primary user.
- A fresh Developer session that picks up an interrupted item — reads the log to recover state.
- Strategist on triage if a claim is filed mid-work and the log clarifies why.
- The Refactor Developer subagent does **not** read it — it reads the diff + W-item file + canonical docs + `coding-standards.md` only (per `refactor-developer-brief.md`). The log is Developer working memory, not part of what the refactor pass reads.

## Parallel-safe field

The `Parallel-safe` field gates batch-mode dispatch (FWADR-016). When `true`, the Orchestrator may dispatch the item concurrently with other `Parallel-safe: true` items in a batch of up to ~3, with one Integrator-QA (Opus 1M) call integrating the batch for one merge, one QA pass on the merged batch, and one refactor pass over the whole batch after that QA passes. When `false` (or unset), the item flows through the per-task peer chain from FWADR-013: Executor → merge → QA subagent → Refactor Developer.

**Judgment rule (Strategist-owned).** `Parallel-safe: true` requires the W-item to be independent of every other W-item in the same plan at the level of **every shared runtime and build surface**, not just `Touches`. Two items with disjoint `Touches` can still conflict on:

- `package.json` / lockfile changes
- Shared configuration (env schema, route registry, feature flag registry)
- Database migration ordering
- Schema changes that other items consume
- Refactor of a callee that other items call
- Shared test fixtures or test-DB seed
- Dev-environment setup (dev-server port, docker-compose service names)

The framework does NOT auto-derive `parallel-safe` from `touches`. The Strategist considers the shared surfaces above and decides explicitly. Whenever `parallel-safe: true`, the W-item file MUST include a `parallel-safe-considered:` list in frontmatter naming what was evaluated — this forces the judgment to be recorded rather than mechanized.

**Default when unset:** `false`. Adopter plans that predate FWADR-016 (no parallel-safe data on any W-item) continue to flow through the per-task peer chain. Strategists backfill the field when they decide to opt items into batch mode. No plan breaks at sync time. Pre-FWADR-020 plans carry parallel-safe as a prose `**Parallel-safe:**` line under `## Execution notes`; both shapes are read by the framework during the soft-migration window.

**Asymmetry: this field gates Orchestrator batch mode only.** Parallel Developer (Developer-mode parallel; FWADR-018) does NOT use `Parallel-safe`. Its non-competing scan reads the index alone — stream-letter clash check + `Blocked by` check — and trusts the stream-letter convention to imply collision risk (same letter = same code-path area = likely shares files). The asymmetry is intentional: Orchestrator batch mode is autonomous and benefits from explicit Strategist curation of shared-infra collisions across `Touches`-disjoint items; Parallel Developer is user-supervised, so the rare cross-stream shared-infra collision (lockfile bump, schema bump, registry edit) surfaces as a merge conflict the user catches in the loop.

## Status state machine

Seven states: `pending`, `in_progress`, `merged`, `held`, `blocked`, `done`, `shipped`.

Every W-item takes one order ([FWADR-049](../dev_framework/adrs/fwadr-049-local-cycle-qa-then-refactor.md)): build behind a feature flag and self-test → the merge to `main` → practical QA on what `main` deployed → one Refactor Developer pass, which removes the flag. `merged` means on `main` behind its flag with QA, the refactor pass or both outstanding; `done` means QA has passed and the refactor pass has finished. There is no review and no QA before the item's merge: the builder's self-test and green CI are the gate.

Orchestrator mode (FWADR-013 sequential, FWADR-016 batch) and Developer mode (FWADR-018) move an item through the same statuses. They differ in who merges and who answers for QA:

- **Orchestrator mode** — the Orchestrator merges on the Executor's self-test and green CI. A fresh QA subagent then does the practical pass on dev and the Orchestrator decides pass or fail from its evidence. On pass it spawns the Refactor Developer.
- **Developer mode** — the Developer merges its own PR on its self-test and green CI and gives the user the link. The user does the QA on dev, inside `merged` (no separate `qa` state). When the user confirms the feature works the Developer spawns the Refactor Developer.

Where a project has no dev that deploys `main`, the flag is a soft switch ([`coding-standards.md`](../dev_framework/coding-standards.md) §"Feature flags") and QA runs `main` at the merge commit with the feature switched on.

A given W-item runs under one mode at a time. The plan-level `Mode` field is the Strategist's recommendation (advisory) — collision-freedom is enforced per W-item by the claim (see §"Mode signaling" below).

### Orchestrator-mode lifecycle

```
      ┌─────────┐
      │ pending │ ← default for newly-added W-items
      └────┬────┘
           │ Orchestrator dispatches Executor
           ▼
    ┌─────────────┐  Integrator-QA files claim    ┌──────┐
    │ in_progress │ ────────────────────────────▶ │ held │
    └──┬──────────┘                               └──┬───┘
       │  ▲                                          │
       │  │                                          │ Strategist
       │  │ Orchestrator                             │ disposes
       │  │ re-dispatches                            │
       │  │                                          │ approve/modify
       │  │ ┌─────────┐                              ├─────────────▶ in_progress
       │  └─│ blocked │ ◀─────────reject─────────────┤
       │    └─────────┘                              │ reject
       │      ▲                                      └─────────────▶ blocked
       │      │ Executor stumped /
       │      │ Integrator integration failure
       │
       │ Executor's self-test + CI green; Orchestrator merges the PR
       ▼
   ┌────────┐  QA still failing at the retry cap
   │ merged │ ───────────────────────────────────▶ blocked (flag off,
   └───┬────┘                                       nothing reverted)
       │  ▲   on main behind its flag; QA on what main deployed
       │  └── QA fail: fixed forward by a new PR; stays merged
       │
       │ QA pass, then refactor pass finished (its PR landed: flag
       │ removed; or nothing to change on a `flag: none` item)
       ▼
    ┌──────┐
    │ done │
    └───┬──┘
        │ Phase exit QA + user approves in the QA view (release tag)
        ▼
   ┌─────────┐
   │ shipped │ ← terminal
   └─────────┘
```

### Developer-mode lifecycle

```
   pending ──▶ in_progress ──▶ merged ──▶ done ──▶ shipped
                  │         │    │      │        │
                  │         │    │      │        └─ phase exit + user approves
                  │         │    │      │           in the QA view (tag)
                  │         │    │      │
                  │         │    │      └─ user's QA passed, then refactor
                  │         │    │         pass finished: its own PR (flag
                  │         │    │         removed) landed after the user
                  │         │    │         checked again what it touched;
                  │         │    │         then cleanup
                  │         │    │
                  │         │    ├─ user does the QA on dev; a fail is
                  │         │    │  fixed forward by a new PR and the
                  │         │    │  item stays merged
                  │         │    │
                  │         │    └─▶ blocked (QA still failing at the retry
                  │         │        cap; flag off, nothing reverted)
                  │         │
                  │         └─ Developer's self-test + CI green → sync
                  │            feature with origin/main (rebase) +
                  │            Implementation log on W-item file +
                  │            Developer merges its own PR and gives the
                  │            user the link
                  │
                  ├─▶ held (Developer files claim; rare; Strategist disposes
                  │         as in Orchestrator mode)
                  │
                  └─▶ blocked (unblockable; user can't move it forward)
```

Confirm + claim: the Developer asks "ready to start coding W-X?" before the `pending → in_progress` flip. When the Developer has built the item behind its flag, tested its own work and CI is green, it **rebases the feature on `origin/main`**, writes the Implementation log, merges its own PR, gives the user the link and flips `in_progress → merged`. The user does the QA on dev; a fail is fixed forward by a new PR. When the user confirms the feature works, the Developer optionally `/compact`s and spawns a Refactor Developer subagent; the item flips `merged → done` when that pass has finished — described in §"`merged` semantics" below.

### Mode signaling (per item, not per phase)

The collision risk between modes is per-W-item, not per-plan. Both modes move an item through the same statuses, so the Status column does not say which mode holds an item; the claim does.

The plan-level `Mode` field is the Strategist's recommendation (see §"Mode field" above). Either mode can claim any `pending` item. An item locks into a mode at claim time: the claim line in the plan's Notes section says which session owns it, and the other mode leaves it alone. Cross-mode collision on a single in-flight item is prevented by PLAN-WRITE DISCIPLINE (read-fresh + commit) at claim time and by the claim line thereafter.

**A per-W-item `Mode` override field is not needed.** Claim attribution lives in the plan's Notes section (`"W-A1 — claimed by Developer YYYY-MM-DD"`) for at-a-glance disambiguation of in-flight items; an explicit per-item field would be redundant.

### Transition table

PLAN-WRITE DISCIPLINE applies to every transition: the writing agent reads the index file fresh, edits it, commits the edit alongside the trigger event (atomically — one commit, all touched files together), and verifies the push. Each writer's role doc / brief inlines the discipline at its write site.

| From → To | Mode | Trigger | Writer | Atomic with |
|---|---|---|---|---|
| `pending` → `in_progress` | Orch | Orchestrator about to spawn Executor | Orchestrator | Dispatch event (Status flip + Branch populate; commit before spawning) |
| `pending` → `in_progress` | Dev | Developer claims item after user confirms "ready to start coding" | Developer | Branch creation + anchor message; one plan-write commit |
| `in_progress` → `merged` | Orch | Executor returns its self-test with evidence and CI is green (batch: Integrator-QA returns `clean` or `partial`); Orchestrator lands the feature on `main` by PR, behind its flag | Orchestrator | The merge commit. QA on what `main` deployed follows |
| `in_progress` → `merged` | Dev | Developer has tested its own work and CI is green; Developer syncs feature with origin/main (rebase), writes Implementation log on W-item file, merges its own PR and gives the user the link | Developer | The PR merge, which carries the Implementation log onto `main`. The user's QA on dev follows |
| `merged` (stays) | Both | QA fails on what `main` deployed: the builder fixes forward by a new PR to `main`; each fix counts against the item's retries | Orchestrator (Orch), Developer (Dev) | No flip. The fix-forward PR's merge; QA runs again on it |
| `merged` → `done` | Orch | QA subagent returned `pass` and the Orchestrator decided pass; then the refactor pass finished: its PR (the flag's removal and any change) landed after a fresh QA subagent passed what it touched (a change that fails QA twice is dropped but for the flag's removal, with a Notes line), or it changed nothing on a `flag: none` item | Orchestrator | The refactor PR's merge, or the "nothing to change" return |
| `merged` → `done` | Dev | User confirmed the feature works on dev; then the refactor pass finished: its own PR (the flag's removal and any change) merged after the user checked again what it touched, or it changed nothing on a `flag: none` item | Developer | The refactor PR's merge, or the "nothing to change" return. Cleanup (worktree + branches) follows |
| `merged` → `blocked` | Both | Retry cap reached with QA still failing. The flag keeps the feature off in production; nothing is reverted | Orchestrator (Orch), Developer (Dev) | Stumped notice (Status flip + index Notes line) |
| `in_progress` → `blocked` | Orch | Executor stumped, or Integrator-QA integration failure (confidence <80%) | Orchestrator | Stumped notice (Status flip + index Notes line) |
| `in_progress` → `blocked` | Dev | Unblockable issue; user can't move work forward | Developer | Stumped notice (Status flip + index Notes line) |
| `in_progress` → `held` | Orch (batch) | Integrator-QA files a claim naming the W-item | Integrator-QA | Claim filing — one commit writes `claims.md` (IC-NNN under Open) + `plan.md` (Status flip) |
| `in_progress` → `held` | Dev | Developer files a claim mid-work (rare; ≥80% confidence acceptance ambiguity) | Developer | Claim filing — same shape as Integrator-QA |
| `held` → `in_progress` | Both | Strategist disposes claim `approve` / `modify` | Strategist | Disposition — one commit moves IC-NNN to Resolved + flips Status |
| `held` → `blocked` | Both | Strategist disposes claim `reject` and W-item is un-actionable | Strategist | Same as above |
| `blocked` → `in_progress` | Orch | Orchestrator re-dispatches with a sharpened brief (an item blocked before its merge) | Orchestrator | Re-dispatch (Status flip + updated Branch if changed) |
| `blocked` → `merged` | Both | The user resolves an item that was blocked after its merge; it is fixed forward by a new PR and QA runs again | Orchestrator (Orch), Developer (Dev) | Re-dispatch (Status flip + index Notes line) |
| `done` → `shipped` | Both | Phase-exit QA passes + user approves the release in the QA view on dev | Orchestrator (Orch-driven phase) or Developer (Dev-driven phase) | The release tag `v<X.Y.Z>` |

The plan is a ledger — stale entries mean the ledger is lying and a future session will dispatch duplicate work or skip done work. PLAN-WRITE DISCIPLINE is the mechanism that keeps the ledger and git in lockstep across all four writing agents.

### `held` semantics

A W-item enters `held` when an open Integration claim names it. Filer depends on mode:

- **Orchestrator (batch) mode:** Integrator-QA files when an integration fix would step outside acceptance (FWADR-016).
- **Developer mode:** the Developer files mid-work when it identifies acceptance ambiguity at ≥80% confidence (FWADR-018, rare path; most ambiguity resolves with the user in real-time).

In both cases: held items have a branch that exists, the branch is preserved during the hold (no Executor or Developer activity), held items do NOT merge to `main` until the claim is disposed. Strategist disposes per the standard claim flow (`held → in_progress / blocked`).

The `held` state replaces the convention (used in earlier FWADR-016 drafts) of leaving claim-blocked items at `in_progress` with a Notes line — that approach left the Status field misleading.

### `merged` semantics

A W-item enters `merged` when its builder has tested its own work, CI is green and its PR has landed on `main`. The code is on `main` and on dev behind its feature flag, off in production, tried by nobody but its builder and not yet reviewed. Two things are outstanding, in this order.

**Practical QA on what `main` deployed.** A fresh QA subagent in Orchestrator mode (`docs/dev_framework/templates/qa-brief.md`), the user in Developer mode; on the project's dev once it runs the merge commit, or on `main` at the merge commit where the project has no dev. A fail is fixed forward: the findings go back to the builder, which fixes them by a new PR to `main`, and the item stays `merged`. Each fix counts against the item's retries; at the cap the item is `blocked` with its flag off and nothing reverted.

**One refactor pass,** straight after QA passes and before the next item starts. A fresh Refactor Developer subagent (`docs/dev_framework/templates/refactor-developer-brief.md`) reads the item's whole diff once against the canonical docs and `coding-standards.md`, decides per finding before it changes anything and declines most, fixes what it keeps, trims the tests the builder left, runs `scripts/check-touches.sh`, reports each `doc-conflict`, and removes the item's flag in a commit of its own, last. It sees the diff, the W-item file and the docs, not the builder's journey, and it sends nothing back to the builder.

What it returns, each ending at `done`:

- **A change.** Always, for a flagged item: at least the flag's removal. QA runs again on what the pass touched, with the feature now on — a fresh QA subagent in Orchestrator mode, the user in Developer mode — and the change lands by its own PR. A fail goes back to the pass once; a second fail drops everything but the flag's removal, with a Notes line.
- **Nothing to change.** Only for a `flag: none` item. No PR opens.
- **A `doc-conflict`.** The code follows a live instruction where an ADR says otherwise. It goes on the plan's Notes and to the user; the ADR is rewritten ([FWADR-027](../dev_framework/adrs/fwadr-027-living-architecture.md)).
- **Something it cannot settle.** A wrong approach, a change of scope, a doc that must change: filed as a claim for a new W-item, holding no item. A merged item is never reverted.

A release never waits for an item: work that is still `merged` ships switched off. No phase exits while any item is `merged`.

### Reconciliation (on session start)

A fresh Orchestrator session MUST reconcile the plan ledger against git reality before dispatching anything. See `orchestrator-bootstrap.md` STEP 0. Check under FWADR-017: every `held` W-item must have a corresponding open IC-NNN entry in `claims.md`. A `held` item with no open claim is a ledger lie — surface to the user, do not auto-fix. An item found at `merged` owes its QA, its refactor pass or both before anything new is dispatched.

A fresh Developer session reconciles similarly per its bootstrap (`developer.md`). The state IS the memory:

- Item at `merged` → the user's QA or the refactor pass is outstanding. Read the W-item's working log file (`w-<id>.log.md`); its latest phase-transition marker says which (`merged, ready for QA` or a QA round → the user's QA; `QA complete` → the refactor pass). For the refactor pass (session reset before the Refactor Developer returned, or before it was spawned): confirm with the user, discard any unfinished `w-<id>/refactor` branch, and re-spawn the Refactor Developer on the item's merge commits before any new work.
- Item at `in_progress` after a context reset → mid-build (coding or self-testing, or pre-`/compact`). Read the working log to recover working context cheaply. If still unclear, confirm with user.
- Item at `held` → awaiting Strategist disposition; skip.
- Otherwise → propose top `pending` item by critical path (using the index's `Blocked by` column to derive the dependency graph).

Summary-table-vs-W-item-section drift is structurally impossible under the folder layout (Status appears once on the index). The pre-FWADR-017 STEP 0 check for that drift retires.

## Integration claims

**Filed by the Integrator-QA in batch mode (FWADR-016), or by the Developer in Developer mode (FWADR-018), when a fix would require stepping outside a W-item's acceptance criteria.** The filer does NOT change scope unilaterally. When confidence in a proposed scope change is ≥80%, the filer adds an integration claim to `claims.md` and flips the named W-item(s) to `held`. The Strategist triages with the user. When confidence is <80%, the filer surfaces to the user immediately as a feature failure — no claim is filed; the W-item moves to `blocked` instead.

In Developer mode the rare-path filing is described in [`developer.md`](../dev_framework/developer.md) §"Claim-filing (rare path)" — most acceptance ambiguity in Developer mode resolves with the user in real-time, but a claim is appropriate when the change has cross-W-item implications or the user isn't immediately available to confirm.

### Where claims live

Integration claims live in `claims.md` inside the plan folder. Two sections — Open and Resolved.

```markdown
# Integration claims — exec-phase-1

## Open

(Open claims — held W-items do not merge until the Strategist + user dispose.)

### IC-NNN — YYYY-MM-DD — {{W-id(s)}} — {{short title}}

**Filed by:** Integrator-QA (batch <ids>) | Developer (Dev-mode session, FWADR-018)
**Confidence:** <pct>
**Proposed scope change:** <what Integrator wants to do but won't do unilaterally>
**Why:** <what forced the proposal — test failing for X, acceptance ambiguous on Y>
**Blocks:** <W-item ids whose merge is held pending resolution>

## Resolved

### IC-NNN — YYYY-MM-DD → resolved YYYY-MM-DD — {{title}}

**Disposition:** approve | reject | modify
**Resolution:** <one-line summary of what the Strategist + user decided>
**Follow-up:** <W-item id if the resolution opened a new item, or "none">
```

### Numbering

Sequential across the plan, `IC-001`, `IC-002`, etc. Numbers persist across open → resolved (the entry moves between sections; the number stays). The Integrator-QA assigns the next unused number when filing.

### Blocking semantics

An open claim blocks **only the named W-items** from merging — those items are at `held` Status. Other W-items in the same batch that aren't named proceed through merge normally. Other batches, sequential work, and Orchestrator forward progress are not blocked. If the Strategist's resolution modifies acceptance or opens a follow-up W-item, the held items either re-enter dispatch (with the updated acceptance, transitioning to `in_progress`) or move to `blocked` pending the follow-up — the Strategist records which in the claim's Resolution line.

### Triage

The Strategist reviews open claims at phase boundaries and on demand, in the same triage pass as `process-exceptions.md`. Dispositions:

- **approve** — Integrator's proposed change is sound. Strategist updates the W-item's acceptance / SOW (in the W-item file), moves the claim to Resolved, flips index Status `held → in_progress`. Integrator-QA re-runs its fix pass on the affected items.
- **reject** — Do not make the change. Strategist moves the claim to Resolved, flips index Status `held → blocked`. The Integrator-QA surfaces a revised plan (or a stumped return) instead.
- **modify** — Strategist revises the proposal in the Resolution line, moves claim to Resolved, flips index Status `held → in_progress`. Integrator re-runs against the revised acceptance.

Every disposition is recorded in the Resolved section. Never delete — the history is the value.

### Atomicity

Three writes touch claim state. Each is one commit:

- **Filing** (Integrator-QA) — `claims.md` (new IC-NNN under Open) AND `plan.md` (Status `in_progress → held` for named W-items). One commit, both files.
- **Disposition** (Strategist) — `claims.md` (move IC-NNN from Open to Resolved with Disposition + Resolution) AND `plan.md` (Status `held → in_progress` or `held → blocked` for named W-items). One commit, both files. If the disposition also revises acceptance, the matching W-item file edit is part of the same commit.
- **No partial states.** A `held` Status with no open claim, or an open claim with no `held` Status, is a ledger lie — see Reconciliation above.

### When a claim is NOT appropriate

- **Ordinary bugs within acceptance.** The Integrator fixes those inline; no claim.
- **Standards violations** (hardcoded values, missing tests, silent fallbacks) within acceptance. Same — the Integrator writes a fix commit per `coding-standards.md`.
- **Confidence <80%.** Surface to the user directly; W-item goes to `blocked`, not `held`. Don't hand the user a low-confidence proposal to chew on.
- **Issues the Integrator caught in its first-pass high-profile scan.** Those are surfaced immediately as feature integration failures, not claims — the distinction is that the first-pass scan catches problems that should halt the batch before deep work, whereas claims emerge from deep work that revealed an acceptance ambiguity.

## Server-work requests (`req-*`)

**Filed by the Researcher role ([FWADR-024](../dev_framework/adrs/fwadr-024-researcher-role.md)) when the project's API works as designed but the design is insufficient for what a hunt needs.** The request states a desired *outcome*, never a design — deciding how (or whether) to build it is the Strategist's.

- **File:** `req-YYYY-MM-DD-<slug>.md`, in the active plan's folder when one clearly fits, otherwise in `docs/execution-plans/inbox/` (the Researcher creates the inbox if missing — deciding the "relevant phase" is Strategist judgment, so when in doubt the request goes to the inbox).
- **Shape:** YAML frontmatter (`type: server-work-request`, `from`, `date`, `status: open`, optional `target-repo`) + three body sections: what the hunt was doing, where the API fell short (evidence), desired capability. Full spec in [`researcher.md`](../dev_framework/researcher.md) §"Server-work requests".
- **Triage:** the Strategist scans both locations at every session start and at phase boundaries. Dispositions land on the request's `status:` line — `accepted (W-<id>)` (folded into a plan as a W-item; inbox files move into that plan's folder), `declined` (with a one-line reason), or `deferred` (with a re-entry criterion). Accepting is a scope decision — user involvement required, same rule as claims.
- Requests are never deleted; a declined request is memory that stops the same hunt from re-raising the same ask.

The format is generic — any role could in principle file one — but today only the Researcher emits and only the Strategist consumes.
