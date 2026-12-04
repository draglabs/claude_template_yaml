# Session policy

**Source of truth for how a Claude Code session executes work on this repo.** Linked from `CLAUDE.md`; editable directly without touching CLAUDE.md.

Applies to any session (any model tier) driving work items from [execution-plans/](../execution-plans/) or equivalent phase plans.

**Project deviations** from this policy live in [`dev_framework_exceptions.md`](../framework_exceptions/dev_framework_exceptions.md), maintained by the project's Strategist. Every agent reads that file alongside CLAUDE.md. This policy doc is canonical — it is not edited per-project.

## Model tiers (role-relative, FWADR-022)

Framework docs and briefs never name literal models — model generations change under the framework. Two named tiers, resolved to concrete model names **at spawn time**:

- **Top tier** — the strongest generally available Claude model in the harness at the moment of spawn. Judgment work: Refactor Developer, Integrator-QA, and judgment-heavy persistent sessions.
- **Work tier** — a cost-efficient tier below the top tier, sufficient for well-briefed, bounded work: Executor, QA subagent, consultants.

The Integrator-QA additionally requires the **long-context variant** available at the top tier (see §"Batch mode").

**Invariant: the code review runs at a tier ≥ the tier that wrote the code.** Subagents inherit the parent session's model by default in the current harness — so the spawner sets the work-tier model *explicitly* for Executors/QA subagents/consultants, and for a Refactor Developer either inherits (when the session itself runs top tier) or explicitly sets the top-tier model. Merge-commit trailers record the **actual resolved model names**, never names copied from a template. See [FWADR-022](adrs/fwadr-022-runtime-recalibration.md).

## Under Paperclip mode

As the `FW_Orchestrator` agent on a Paperclip board this policy is unchanged;
[`paperclip-mode.md`](paperclip-mode.md) holds every difference
([FWADR-040](adrs/fwadr-040-paperclip-mode.md)).

## Roles

| Role | Played by | Responsibility |
|---|---|---|
| **Orchestrator** | The active Claude Code session. | **Dispatcher + QA decider + merger.** Picks the next W-item, pre-creates the worktree off `origin/${INTEGRATION_BRANCH}`, dispatches the Executor, spawns the QA subagent and decides pass or fail from its evidence in the user's place, owns the retry loop, merges, pushes, then spawns the Refactor Developer. Does NOT write code. Does NOT test with its own hands. Does NOT open diffs or `src/` directly — reads the subagents' returns instead (which may cite `file:line`). |
| **Executor** | Work-tier subagent spawned via Agent tool by the Orchestrator. | **Builder.** Writes code + tests in a pre-created worktree, tests its own work, commits to the feature branch, returns a code-only package with that evidence. Spawns no one. Does NOT merge or push. |
| **QA subagent** | Work-tier subagent spawned fresh via Agent tool **by the Orchestrator** — every W-item before its merge, what a refactor pass touched, and phase exit. | **Practical pass.** Does the feature work and present as the item says: runs it, tries the acceptance criteria, tries to break it. Reads no diff, judges no code. Returns `pass` or `fail` with findings and evidence; an item with nothing to run says so in one line. Cleans up test artifacts. |
| **Refactor Developer** | Top-tier subagent spawned fresh via Agent tool **by the Orchestrator**, after the merge. | **The one code review.** Reads the whole diff once against canonical docs + coding standards, decides per finding (expected to decline most), fixes what it keeps, trims tests, runs `scripts/check-touches.sh`. Sends nothing back to the Executor. Returns what it changed (or "nothing to change"), what it declined and why, claims, and doc-conflicts. |
| **Integrator-QA** | Top-tier long-context subagent spawned via Agent tool **by the Orchestrator** — batch mode (FWADR-016) only, end of parallel batch. | Integrates N parallel-safe W-item branches, resolves merges, runs the full test suite (including live/Playwright) and the practical QA over the batch, fixes within acceptance, files claims for scope changes. |
| **Doc Consultant** | Work-tier subagent spawned by any role. | Reads the doc corpus and answers a targeted question. Returns a short citation-backed answer. Does not modify files. |
| **Code Consultant** | Work-tier subagent spawned primarily by the Strategist. | Reads code and answers a targeted question. Returns a short citation-backed answer. Does not modify files. |

Briefing templates for each subagent role live in [`templates/`](templates/). Load them when spawning a subagent — not at session start.

**Hard constraint of the runtime: subagents cannot spawn subagents.** Confirmed by Anthropic's Agent SDK docs and by GitHub issue history. Under this policy every subagent is a peer under the Orchestrator. See [FWADR-013](adrs/fwadr-013-peer-dispatch.md) for the decision record.

### Dispatch flow

One order for every W-item ([FWADR-049](adrs/fwadr-049-local-cycle-qa-then-refactor.md)):

```
User ↔ Orchestrator
           │
           ├─▶ Executor (work tier, worktree) ── code + self-test evidence ─▶ Orchestrator
           │
           ├─▶ QA subagent (work tier, fresh) ── pass | fail + evidence ───▶ Orchestrator
           │       │
           │       └─ Orchestrator decides. On fail: findings go back
           │         to the Executor, then a fresh QA subagent.
           │         Consumes one retry.
           │
           ▼ on pass (or retry cap + escalation)
       Orchestrator ──▶ merge PR to main            (Status: merged)
           │
           ├─▶ Refactor Developer (top tier, fresh) ── changed | nothing,
           │       │                          declined, claims, doc-conflicts
           │       └─ if it changed anything: QA subagent on what it
           │         touched ─▶ its own PR to main
           │
           ▼ refactor pass finished                  (Status: done)
       auto-advance
           │
           (at phase boundary + user OK)
           ▼
       user approves in the QA view → release tag → production CI deploy
```

**Docs before code is checked at dispatch:** an item whose architectural addition has no merged doc stays `pending` and goes to the Strategist.

## Tiered execution pattern (sequential mode)

Applies to sequential-mode (per-task) dispatch — W-items with `Parallel-safe: false` or unset. For batch-mode dispatch (`Parallel-safe: true`), see §"Batch mode" below; batch mode does NOT use tier-based retry caps, it uses verdict-driven outcomes from the Integrator-QA.

All tiers run the same cycle and differ only in **how many retries the Orchestrator gets before escalating**. "Retries" means attempts **after** the initial build: `retries: 2` means build → QA, and if QA fails, up to 2 more (Executor fix cycle with the findings → QA) loops.

| Tier | Bucket | Retries | Total loops | Notes |
|---|---|---|---|---|
| **XS** | Easy | 2 | 3 | Trivial edits. |
| **S** | Easy | 2 | 3 | |
| **M** | Unknown tier | 2 | 3 | Ambiguous effort — same budget as easy by default. |
| **L** | Hard | 3 | 4 | |
| **XL** | Hard | 3 | 4 | Split if > 4h. |
| ⚠️ override | — | 3 | 4 | Locks to Hard regardless of base tier. |

**Every W-item** gets a worktree + a feature branch (`w-<id>/<slug>`), and every tier gets the QA subagent and the refactor pass. Nothing lands on `main` except via a merged PR after QA passes.

### How the retry budget is used

- **Initial attempt:** build, then QA. NOT a retry.
- **Each retry:** a QA `fail` triggers one Executor fix cycle (§"Orchestrator-owned retry mechanics") with the findings verbatim, then a fresh QA subagent. One fix cycle consumes one retry.
- **Exhaustion:** on retry cap reached with QA still failing, Orchestrator escalates to the user (see §"When to escalate to the user"). The W-item flips to `blocked` in the plan.
- The refactor pass consumes no retries.

### Orchestrator-owned retry mechanics

Retry state lives in the Orchestrator session; it is NOT written to the plan ledger. The plan records only Status transitions (`pending` → `in_progress` → `blocked` / `merged` → `done` → `shipped`) — retry counts are ephemeral.

Two retry mechanisms exist ([FWADR-022](adrs/fwadr-022-runtime-recalibration.md)):

- **Continuation (default).** The Orchestrator sends the QA findings to the *same* Executor via SendMessage — context intact, cheapest path. The message carries the findings and evidence verbatim and one instruction: "fix these findings; do not reopen the original scope."
- **Fresh dispatch.** A new Executor spawned via the Agent tool with a rebuilt brief containing: the feature branch name (worktree already exists; Executor checks out the existing commits), the full verbatim findings, and the same no-scope-reopen instruction. **Mandatory** when either of:
  1. The same finding (or its direct descendant) comes back after a continuation — one continuation per finding, then fresh eyes.
  2. The prior Executor is no longer reachable (session ended, agent expired).

Either mechanism consumes one retry against the tier cap.

The Executor writes a new commit on top of the existing ones — **no rebase, no amend.** The chain of fix-commits shows the loop's work.

Escalation triggers and non-triggers are stated once in §"When to escalate to the user".

### The refactor pass

Runs once per W-item, straight after its merge and before the next dispatch ([FWADR-049](adrs/fwadr-049-local-cycle-qa-then-refactor.md)).

1. Orchestrator pre-creates a worktree off the merged `origin/${INTEGRATION_BRANCH}` on branch `w-<id>/refactor` and spawns a fresh Refactor Developer (`templates/refactor-developer-brief.md`) on the item's merge commit.
2. **Nothing to change** → no PR opens; the item flips `merged → done`.
3. **A change** → a fresh QA subagent runs on what it touched. On `pass` the change lands by its own PR. On `fail` the findings go back to the same Refactor Developer once; a second `fail` drops the change, with a Notes line on the plan. Either way `merged → done`.
4. **Claims** — what it cannot settle: a wrong approach, a change of scope, a doc that must change. The Orchestrator files each as an open IC-NNN entry that holds no item; the Strategist turns it into a new W-item or rejects it (§"Claim resolution"). A merged item is never reverted.
5. **Doc-conflicts** — code that follows a live instruction where an ADR says otherwise — go on the plan's Notes and to the user; the ADR is then rewritten ([FWADR-027](adrs/fwadr-027-living-architecture.md)).

Only the plan's `merged` status makes the pass happen, so no phase exits and no release is proposed while any item is `merged`.

## Batch mode

An alternative dispatch path for W-items marked `Parallel-safe: true` on the plan. Decided in [FWADR-016](adrs/fwadr-016-batch-mode-integrator-qa.md). When multiple parallel-safe W-items are ready to dispatch, the Orchestrator runs them as a batch instead of serially.

### Batch dispatch flow

```
Orchestrator
  ├─▶ Executor (worktree, work tier) — W-X1   ─┐
  ├─▶ Executor (worktree, work tier) — W-X2   ─┤  concurrent,
  ├─▶ Executor (worktree, work tier) — W-X3   ─┘  ~3 cap
              │
              ▼ all return with PASS shapes (Tests + Self-check included)
         Orchestrator
              │
              ▼
  ─▶ Integrator-QA (top tier, long-context; sees all N worktrees)
              │
              ├─ First pass: high-profile scan
              │     └─ red flag + <80% confidence → integration-failure
              │                                    (surface to user; no merge)
              │
              ├─ Deep pass: pull → merge → test (incl. Playwright) →
              │     practical QA over the integrated batch
              │     └─ fix within acceptance
              │
              ├─ Scope-change path (outside acceptance)
              │     ├─ ≥80% confident → file IC-NNN claim on plan; named
              │     │                    W-items held, unnamed proceed
              │     └─ <80% confident → integration-failure (surface)
              │
              ▼
         Orchestrator merges clean items to main (Status: merged)
              │
              ▼
  ─▶ Refactor Developer — ONE pass over the whole batch
              ▼
         merged items → done → auto-advance
```

### How batch mode differs from sequential mode

| Concern | Sequential (FWADR-013) | Batch (FWADR-016) |
|---|---|---|
| Practical QA before merge | Per-item QA subagent | Integrator-QA, over the integrated batch |
| Refactor pass after merge | One per item | ONE pass over the whole batch |
| On a QA `fail` | Executor fix cycle + fresh QA subagent, counted against cap | Integrator-QA fixes inline within acceptance — no Executor bounce. Claim path handles scope issues. |
| Merge authority | Orchestrator, after QA passes | Orchestrator, after Integrator-QA returns `clean` or `partial` (only clean items merge on partial) |
| Conflict resolution | Orchestrator (conflicts rare — one branch merges at a time) | Integrator-QA (single long-context view sees all diffs; conflicts more likely given concurrent work) |

### Eligibility

A W-item is batch-eligible iff:
1. The plan has `Parallel-safe: true` on the item.
2. All W-ids in the item's `Blocked by` column on the index are `done` or `shipped`.
3. No open Integration claim (IC-NNN) on the plan names it as a Blocked item.

The Orchestrator groups up to ~3 eligible items into a batch and dispatches them concurrently. Items that fail eligibility at the moment of dispatch (e.g., a `Blocked by` entry just flipped to blocked) sit out the current batch and are reconsidered for the next one.

### Integrator-QA retry model

Unlike per-task retries, batch-mode does not have a fixed "retry cap." The Integrator-QA either:

- **Returns `clean`** — all items in the batch merged. Auto-advance.
- **Returns `partial`** — some items merged, others held by open claims. Auto-advance on the clean items; named-blocked items wait for Strategist+user claim resolution.
- **Returns `integration-failure`** — first-pass red flag or low-confidence scope issue. Nothing merged. Surface to user immediately.
- **Returns `stumped`** — deep pass revealed something the Integrator can't resolve, including within-acceptance. Nothing merged. Surface to user.

There is no "re-run the Integrator-QA" loop the way sequential mode runs QA loops. If the Integrator can't close a batch, the user decides next steps. Re-dispatching Executors to the same items with sharpened briefs is one option the user may choose, but it's a user decision, not an automatic retry.

### Claim resolution

Integration claims (IC-NNN) live in `claims.md` inside the plan folder under the FWADR-017 layout, or inline on the single-file plan under the pre-FWADR-017 layout — see `execution-plans/README.md §"Integration claims"`. Filing a claim is the Integrator-QA's `in_progress → held` write (atomic with the IC-NNN entry). The Strategist triages alongside `process-exceptions.md` at phase boundaries and on demand. Dispositions (`approve` / `reject` / `modify`) are recorded with the claim and flip the named W-items' Status atomically: `held → in_progress` on approve/modify, `held → blocked` on reject. After the Strategist's disposition the Orchestrator re-dispatches affected items at its next eligibility check (either as a small batch or sequentially, depending on updated `Parallel-safe` status). The Orchestrator's cadence is "continue forward progress on unblocked items; revisit held items after Strategist disposition."

## Status ledger (non-negotiable)

Status writes on the active execution plan are **atomic with the git events that trigger them**. Under [FWADR-017](adrs/fwadr-017-plan-folder-restructure.md) and [FWADR-018](adrs/fwadr-018-developer-role.md), four agents share the writer authority — each owns a distinct subset of transitions:

- **Orchestrator** (Orchestrator-mode phases) — owns most transitions:
  - `pending → in_progress` on Executor dispatch (commit the plan update **before** spawning the Executor; no "update later").
  - `in_progress → merged` alongside the merge commit: on `main`, refactor pass outstanding.
  - `merged → done` when the refactor pass has finished (its PR landed, or it changed nothing).
  - Files the IC-NNN claim a refactor pass returns, as an open entry in `claims.md` that holds no item.
  - `in_progress → blocked` on Executor stumped or Integrator-QA integration failure.
  - `blocked → in_progress` on re-dispatch with sharpened brief.
  - `done → shipped` once the release tag that carries the item is cut.
- **Integrator-QA** — owns `in_progress → held` (Orchestrator batch mode). Atomic with filing an IC-NNN claim: one commit writes both `claims.md` (new entry under "## Open") and the index `plan.md` (Status flip on every named W-item). Under the pre-FWADR-017 single-file layout the same commit edits the inline claims section and the per-W-item Status fields.
- **Strategist** — owns `held → in_progress` (claim approve / modify) and `held → blocked` (claim reject). Atomic with claim disposition: one commit moves the IC-NNN entry from "## Open" to "## Resolved" on `claims.md` AND flips the named W-items' Status on the index. If the disposition revises acceptance, the W-item file edit is part of the same commit.
- **Developer** (Developer-mode phases) — owns Developer-mode lifecycle transitions ([FWADR-018](adrs/fwadr-018-developer-role.md)):
  - `pending → in_progress` on item claim (atomic with branch creation + the user-anchor message).
  - `in_progress → merged` when the user confirms the feature works (atomic with the merge to `main` + Implementation log written on the W-item file; the Developer then spawns a Refactor Developer subagent).
  - `merged → done` when that refactor pass has finished.
  - `in_progress → blocked` when an issue is unblockable.
  - `in_progress → held` when filing a claim mid-work (rare path; same shape as Integrator-QA's claim filing).
  - `done → shipped` when the phase is Developer-driven, once the release tag that carries the item is cut.

A retry dispatch (`blocked → in_progress`) does NOT increment any counter on the plan — the W-item simply moves through Status. Retry counts are role-internal (Orchestrator's tier-based caps, Developer's user-mediated re-engagement).

**Mode coexistence per item (FWADR-018 §"Mode field is advisory, not binding").** Orchestrator and Developer modes both write Status. Both modes move an item through the same statuses; they differ in who answers for QA — the Orchestrator or the user. Plans carry a Strategist-set `Mode` field as a recommendation (advisory, not binding); mixed-mode phases are allowed. An item locks into a mode at claim time: the claim line in the plan's Notes section says which session owns it, and the other mode leaves it alone.

PLAN-WRITE DISCIPLINE — the read-fresh / Edit / single-commit / verify-pushed sequence — applies at all four write sites. The Orchestrator's discipline lives in [`templates/orchestrator-bootstrap.md`](templates/orchestrator-bootstrap.md) (top of file). The Integrator-QA's lives in [`templates/integrator-qa-brief.md`](templates/integrator-qa-brief.md) §STEP 3. The Strategist's lives in [`strategist.md`](strategist.md) §"Plan-write discipline (claim disposition)." The Developer's lives in [`developer.md`](developer.md) §"Plan-write discipline (Developer)."

Full state machine + transition rules + transition table are in [`../execution-plans/README.md`](../execution-plans/README.md) §"Status state machine."

### Why this matters

The plan is a ledger. A stale ledger causes:
- Fresh Orchestrator sessions re-dispatch work that's already in flight.
- Phase-exit gates pass over done-but-unmarked items, leaving them un-shipped.
- The user loses visibility into whether the system is working or stuck.

A ledger that lies is worse than no ledger — future sessions act confidently on bad data.

### CLAUDE.md is NOT a live dashboard

CLAUDE.md's Status line is a one-liner ("Phase 2 active, stream A in flight") pointing at the active execution plan. It does NOT list per-W-item state. If you catch yourself editing W-item status in CLAUDE.md, stop — that belongs in the plan doc.

### Reconciliation on session start

On Orchestrator bootstrap, STEP 0 reconciles the ledger against git reality. See [`templates/orchestrator-bootstrap.md`](templates/orchestrator-bootstrap.md) STEP 0. If the plan says `pending` but a branch with commits exists, or if the plan says `in_progress` on a branch that's been deleted, the Orchestrator surfaces the discrepancy to the user before dispatching anything new. An item found at `merged` owes its refactor pass first.

## Auto-advance after merge

After merging to **`main`** and finishing the item's refactor pass (Status `done`), **immediately orient on the next W-item**. No "Ready for your go?" pause.

**Pause only if:**
- Retry cap was exhausted and the W-item flipped to `blocked`.
- Next item has unresolved dependencies.
- Orchestrator confidence is `low`.
- User explicitly asked to pause.
- CI on `main` (remote-hosted mode) is still running or has reported failure — wait for green before starting the next item, so `main` doesn't accumulate broken commits.

**Auto-advance does NOT apply to the release.** After the user approves it, pause. Wait for production CI confirmation; wait for the user to confirm prod landed cleanly before starting the next phase.

## Mandatory overrides

- **⚠️ items** — bumps the retry cap to 3 regardless of tier.
- **🔍 items** — The Orchestrator runs the spike directly (research, not code). 2h max. No Executor dispatch. Validate conclusions in the real runtime environment, not simplified tests. This is the ONE case where the Orchestrator touches content, because there's no diff to produce.
- **🧪 items** — the practical QA must run the feature live; "nothing to run" is not an accepted return.
- **Parallel execution** — only for dependency-graph-independent W-items marked `Parallel-safe: true` on the plan (see [FWADR-016](adrs/fwadr-016-batch-mode-integrator-qa.md) and `execution-plans/README.md §"Parallel-safe field"`). Two dispatch paths:
  - **Batch mode (Parallel-safe: true):** Orchestrator dispatches up to ~3 concurrent Executors, one worktree each. When all return, a single Integrator-QA (top tier, long-context) call integrates and QAs the batch. See §"Batch mode" below.
  - **Sequential mode (Parallel-safe: false or unset):** Orchestrator runs each W-item through its own cycle serially. This is the FWADR-013 default.
  Practical cap on batch size is ~3 W-items — wider batches increase Integrator-QA blast radius on failure.
- **Doc questions → Doc Consultant, not inline reads.** When the Orchestrator needs to check a locked decision, cross-reference acceptance criteria, or verify a constraint, spawn a Doc Consultant subagent instead of reading the docs inline. The Consultant's 10-line answer costs far less context than loading 3 full docs. Exception: docs already loaded at session start (Layer 1).
- **Strategist code questions → Code Consultant.** The Strategist does not load project `src/`. When it needs a code-level fact to approve a plan or verify a claim, it spawns a Code Consultant subagent.
- **Code-quality rules live in the subagent layer.** The Orchestrator does not carry `docs/dev_framework/coding-standards.md`. TDD, no-hardcoded-values, and fail-loudly enforcement happens in the Executor brief (authoring) and the Refactor Developer brief (fixing after the merge).

## Trust but verify

The Orchestrator called each subagent itself, so provenance is mechanical: the Agent tool results are in its own message history, each with an `agentId`.

On each subagent return the Orchestrator checks:

1. **Executor return.** Confirms the worktree branch exists and matches the claimed `w-<id>/<slug>` name. Reads the 1-line diff summary and the Files touched list. Flags scope creep (files outside the brief's Touches) — this is the one code-level check the Orchestrator does before the merge. Confirms the self-test evidence is there.
2. **QA return.** Reads `pass` / `fail`, the findings and the evidence, and **decides pass or fail in the user's place**. A `pass` counts only when every acceptance criterion carries evidence (a command and its output, a screenshot), or the one line saying there is nothing to run; a criterion without evidence goes to a fresh QA subagent, not to the merge. On `fail`, the findings go to the Executor.
3. **Refactor Developer return.** Reads what it changed, what it declined and why, claims and doc-conflicts, and acts per §"The refactor pass".

The Orchestrator does NOT open diffs or source files directly. Returns cite `file:line`; it reads the citations as evidence, not the code. Code reading stays in Executor and Refactor Developer contexts.

## Orchestrator model choice

The **top tier** is preferred when the Orchestrator's judgment is likely to matter (⚠️ density, ambiguous QA evidence, scope-creep calls). The **work tier** remains sufficient for phases of routine W-items where most items pass QA first time.

## Branching and isolation (main → release)

The branch model is trunk ([FWADR-035](adrs/fwadr-035-git-flow-mode.md)). There is no `dev` branch: feature branches (`w-<id>/<slug>`) are cut from `main` and land on `main` **by PR**, one per finished W-item, merged on the git host. A push to `main` deploys the dev environment; a **release tag** `v<X.Y.Z>` on `main` releases production. Sourcing `.env` derives `INTEGRATION_BRANCH`, which is always `main`; command snippets use `${INTEGRATION_BRANCH}`. A project that still has a `dev` branch converts per [`migration-guide-trunk.md`](migration-guide-trunk.md).

**The release is mechanically gated** ([FWADR-023](adrs/fwadr-023-main-push-guard.md)): the framework sync installs a git pre-push guard into every code repo's `.git/hooks/pre-push` that rejects every tag push and every direct push to `main`, with no bypass. No agent and no laptop pushes the release tag: the project's `release` CI job cuts it on the git host when the user presses **Approve** in the QA view on dev ([`dev-environment.md`](dev-environment.md) §"Release by approval", [FWADR-042](adrs/fwadr-042-qa-view-release.md)). Host-side protection of `main` and `v*` tags is recommended in addition where the git host supports it (Strategist first-contact interview).

```
feature (w-<id>/<slug>) ───PR────▶ main ──Approve in QA view: tag v<X.Y.Z>──▶ (same commit)
                                    │                                        │
                                    ▼                                        ▼
                          CI deploys dev env                       CI deploys production
                          (local: no deploy; remote: dev server)   (always remote)
```

See [`dev-environment.md`](dev-environment.md) for local vs remote dev mode.

Every W-item follows one of two flows depending on its `Parallel-safe` field (see §"Batch mode" above and [FWADR-016](adrs/fwadr-016-batch-mode-integrator-qa.md)). The sequential flow described below is per-task mode (FWADR-013); batch-mode items follow the batch flow in §"Batch mode" §"Batch dispatch flow" instead of steps 3–5 below.

### Sequential mode (Parallel-safe: false or unset)

1. **Orchestrator** pre-creates the worktree explicitly off `origin/${INTEGRATION_BRANCH}` with `git worktree add -b w-<id>/<slug> <path> origin/${INTEGRATION_BRANCH}`, then dispatches the Executor via the Agent tool (WITHOUT the `isolation: "worktree"` flag — the Orchestrator owns worktree creation under this model). The Executor works inside the pre-created worktree. The standard worktree path is `/tmp/worktrees/<project>/w-<id>-<slug>`, where `<project>` = `basename $CODE_ROOT` (the git repo name; see [`context-management.md §Project layout`](context-management.md#project-layout)). Under split layout this is the `$CODE_SUBDIR` name; under flat layout it is `basename $PROJECT_DIR`.

   **Mechanism, not intention.** The Agent tool's `isolation: "worktree"` flag creates a worktree from the parent session's current HEAD. If the Orchestrator happens to be sitting on `main` (or any other branch) when it dispatches, the worktree — and therefore the feature branch — inherits THAT base. Rule compliance here requires the Orchestrator to pre-create the worktree off `origin/${INTEGRATION_BRANCH}` explicitly so the base becomes a literal command-line argument. "I read the rule" is not enforcement. The command is.

2. **Executor** writes code + tests inside the worktree, commits to the feature branch, runs its own Tier 1 tests + coding-standards self-check, runs the feature, returns a code-only package to the Orchestrator.

3. **Orchestrator** spawns a fresh QA subagent on the worktree and decides from its evidence. On `fail`: one Executor fix cycle per §"Orchestrator-owned retry mechanics", then a fresh QA subagent. Retry cap per tier.

4. **Orchestrator** verifies the returns per §"Trust but verify", lands the feature branch on **`main`** by PR ([FWADR-035](adrs/fwadr-035-git-flow-mode.md)); Status `merged`. If remote-hosted dev, CI now deploys to `{{sub}}.dev.{{website}}.com`: confirm the dev harness is green on that deploy and post the result link on the W-item ([`dev-environment.md`](dev-environment.md) §"Test tiers and the dev harness").

5. **Orchestrator** runs the refactor pass (§"The refactor pass"); Status `done`. Auto-advance to next W-item.

### Batch mode (Parallel-safe: true)

Same worktree pre-creation discipline per item (step 1), same Executor self-test discipline (step 2). Differences:

- Orchestrator dispatches up to ~3 Executors concurrently.
- When all N Executors return, Orchestrator spawns a single Integrator-QA (top tier, long-context) that integrates and QAs the batch (replaces step 3).
- Integrator-QA returns `clean` / `partial` / `integration-failure` / `stumped`. On `clean`, Orchestrator merges every item. On `partial`, Orchestrator merges the non-blocked items and leaves the claim-blocked items for Strategist disposition. On `integration-failure` or `stumped`, Orchestrator surfaces to the user (no merge).
- Fix commits authored by the Integrator-QA are already on the batch's branch when its return lands; Orchestrator does not re-merge those.

Production is NOT touched per W-item. The release tag is cut only at the phase boundary (see §"Phase exit gate" below).

### Commit authorship

Merge commit on **`main`** (per W-item). The **Lessons learned** block is required — pasted verbatim from the Executor's pass shape. This is the user's primary post-hoc visibility into what the Executor experienced.

```
Merge w-a2/some-feature: short description

<diff 1-line summary from Executor>

Executor: <model resolved at spawn> (worktree-isolated)
QA: <model resolved at spawn>, pass
Retries used: <n>/<retries>

Lessons learned:
  - <bullet from Executor pass shape, verbatim>
  - <bullet>

Co-Authored-By: Claude <executor model> <noreply@anthropic.com>
```

A refactor pass's merge commit (`Refactor w-a2: <what changed>`) names its Refactor Developer and QA models the same way.

Model lines record the **actual model names resolved at spawn time** — never copy literal names from a template. A trailer that names a model the agent didn't run on is a ledger that lies (FWADR-022).

If the Executor's return came back without Lessons learned, the Orchestrator bounces back and asks — does NOT merge with an empty block. (Exception: Executor wrote "Nothing surprising." That's a valid Lessons-learned value.)

### Release

At phase exit, after QA passes on the dev environment, the user works the deployed commit's checklist in the QA view on dev and presses **Approve**; the project's `release` CI job cuts the tag `v<X.Y.Z>` on that commit and production CI deploys it ([`dev-environment.md`](dev-environment.md) §"Release by approval"). No agent pushes a tag — the pre-push guard (FWADR-023) blocks every tag push.

No auto-advance on the release — the Orchestrator pauses after the user approves it to let the user confirm production deploy landed cleanly before starting the next phase.

## Phase exit gate (and the release)

All W-items done is necessary but not sufficient. Phase exit requires **demonstrating every exit criterion live on the dev environment**, then the user's approval in the QA view, which cuts the release tag.

### Steps

1. Confirm every W-item in the phase is `done` — none `blocked`, none `merged` (refactor pass outstanding; run it first).
2. Tier 1 green in CI on `main`; Tier 2 and Tier 3 green on the dev harness page.
3. Apply all pending migrations (on the dev environment or locally if local-hosted).
4. Wait for CI on the head of `main` to pass and deploy the dev environment — this is the exact commit the tag will release.
5. **Orchestrator spawns a QA subagent against `{{sub}}.dev.{{website}}.com`** (the same peer-dispatch pattern as per-W-item QA; spawn context is "phase exit"). Record pass/fail per criterion.
6. Report per-criterion results to the user. **Explicit user authorization required to proceed.** The user sees the QA verdict; the user approves in the QA view or holds.
7. The user works the checklist in the QA view on dev and presses **Approve**; the `release` job cuts the tag `v<X.Y.Z>` ([`dev-environment.md`](dev-environment.md) §"Release by approval"). Production CI deploys the tag.
8. Optional post-release smoke test against production URL (`{{sub}}.{{website}}.com`). Strongly recommended for phases that touched critical paths (auth, billing, data migration). Not mandatory.

### Failure modes

- **Criteria fail on dev** → re-open the failing W-ids. Fix by PR to `main`. Re-run the gate. No release yet.
- **Criteria pass on dev, user withholds authorization** → not a failure, just a hold. `main` continues to accumulate W-items if there are follow-ups; production stays where it is.
- **Production CI fails after the release** → unusual (dev-environment CI already passed on the same code), but possible if prod environment differs from dev. Fix forward on `main` and release a new tag — never move a pushed tag. Investigate the divergence; document in `execution-incidents.md`.

### Why user authorization is explicit here

Every W-item merge to `main` is automated (Orchestrator decides). Every release is a user decision. This is the single point where human judgment gates production.

## When to escalate to the user

The Orchestrator relays to the user when:

- Retry cap exhausted on a W-item with an unresolved concern.
- Executor returned "brief ambiguity at confirm" — no code produced, the brief needs judgment the Orchestrator can't provide.
- A W-item returned with architectural ambiguity the Orchestrator cannot resolve (locked-decision collision, plan contradiction, scope ambiguity).
- A sensitive surface (auth, keys, billing, data migration) surfaced a QA finding the retry loop couldn't close, or a Refactor Developer claim.
- A W-item consumed substantially more than the effort-estimate budget (> 50% over).
- A spike (🔍) diverged from the expected approach.

The Orchestrator does NOT escalate when:

- QA passed within the retry cap — merge, refactor pass, auto-advance, no interruption.
- A single retry closed the finding cleanly.

## Automatic re-orientation on context resets

Claude Code loses context on four paths: fresh startup, `--resume`, manual `/clear`, automatic or manual `/compact`. Two `SessionStart` hooks fire on all four — wired in `.claude/settings.json`, runs in order:

1. **`.claude/hooks/sync-framework.sh`** — destructively syncs `docs/dev_framework/` and `.claude/hooks/` from the canonical `claude_template_yaml` repo, initializes `docs/framework_exceptions/` if missing, and refreshes the framework-managed block of CLAUDE.md. See §"Framework sync on context resets" below and [FWADR-014](adrs/fwadr-014-framework-sync-on-session-start.md).
2. **`.claude/hooks/session-reorient.sh`** — injects a role re-orientation instruction tailored to the reset `source`. The hook routes by source and tells the session which docs to re-read and — for Orchestrators — to run the ledger reconciliation before dispatching. See [FWADR-012](adrs/fwadr-012-auto-reorient-hook.md).

Both are mechanical enforcements of rules that used to be English-only: "re-read the SOP after context loss" and "keep the framework canonical." Each one is a command, not a hope.

Hooks are canonical to the template; projects that adopt the template inherit them automatically through the framework sync itself. Project-specific deviations go in [`dev_framework_exceptions.md`](../framework_exceptions/dev_framework_exceptions.md), not by editing the hooks.

**After `/compact` or `/clear`, send a one-word trigger** (`ack`, `continue`, `role?`) to get the session to re-orient. Claude Code is turn-reactive: SessionStart hooks inject the re-orientation text into Claude's context, but Claude cannot produce a message without a user turn. The first user message after a reset is what triggers the acknowledgement and any role question. This is a Claude Code platform constraint, not a framework choice — see FWADR-012 §"What this does NOT do".

## Framework sync on context resets

`docs/dev_framework/*` is canonical — it is maintained in the `claude_template_yaml` source repo and copy-pasted into every adopting project. The sync hook enforces this:

- **Template root discovery:** `.env` file `CLAUDE_TEMPLATE_ROOT=` line → `../claude_template_yaml` → `../../claude_template_yaml` → `../../../claude_template_yaml`, in priority order. Shell environment variables are intentionally not consulted. Missing root: hook warns and skips.
- **Template-self detection:** if the current project's resolved path equals the template root's, the hook reports "no sync needed" and exits. This repo is safe from syncing onto itself.
- **Destructive sync of `docs/dev_framework/`** via `rsync -a --delete` — any local edits are silently overwritten. Adopters who need framework changes open a PR against the template repo, not against their local copy.
- **Destructive sync of `.claude/hooks/`** via the same pattern — hooks are part of the canonical machinery.
- **Main-push guard installation** ([FWADR-023](adrs/fwadr-023-main-push-guard.md)) — the synced `git-guard-pre-push.sh` is installed into `.git/hooks/pre-push` of every code repo under the project (flat-layout root and every immediate subdir with `.git/`). Idempotent; never overwrites an adopter-owned pre-push hook (warns instead).
- **VS Code Terminal Relay hooks** ([FWADR-046](adrs/fwadr-046-terminal-relay-hooks.md)): when the relay runs on this machine, its hook entries are merged into `.claude/settings.local.json`. Otherwise nothing changes.
- **Idempotent init of `docs/framework_exceptions/`** from pristine stubs at `$TEMPLATE_ROOT/docs/dev_framework/_stubs/framework_exceptions/`. Only files that don't exist get created; existing files are preserved.
- **CLAUDE.md managed-block reconciliation.** The block between `<!-- BEGIN FRAMEWORK MANAGED -->` and `<!-- END FRAMEWORK MANAGED -->` in the local CLAUDE.md is replaced with the template's corresponding block. Content outside those markers is never touched.
- **Failure posture:** every step warns and continues on error. Framework sync is value-add, never a blocker for session start.

See [FWADR-014](adrs/fwadr-014-framework-sync-on-session-start.md) for rationale, alternatives considered, and acceptance criteria.

## Policy propagation

- **New sessions:** CLAUDE.md points here. Policy edits take effect at next session.
- **Current session:** user prompts "policy updated, reread" → session fetches.
- **Review cadence:** every phase boundary, check if the dispatch pattern is paying off — measure retry rates, escalation rates, time-per-W-item.

## When to suspend this policy

### Emergency bypass (production fire)

Peer-dispatch discipline is for normal operations. When production is on fire and the fix is small and obvious, the user can invoke emergency bypass with: **"skip review, just ship it."**

Under bypass:

1. **Orchestrator writes the fix itself and lands it by an expedited PR to `main`**, merged at once — no Executor, no QA subagent, no review offer. The pre-push guard (FWADR-023) blocks a direct push to `main` and every tag push even during a fire; there is no bypass. This is the single explicit exception to "Orchestrator doesn't write code." CI deploys the dev environment.
2. **Commit with a `[bypass]` tag** in the first line, plus a one-line reason:
   ```
   [bypass] Fix null-deref on /api/login — prod error rate spike

   Reason: blocking all logins as of <timestamp>. Peer dispatch
   suspended per user request. Refactor pass within 24h.
   ```
3. **The user approves the fix in the QA view on dev**; the `release` job cuts the tag and production CI deploys ([`dev-environment.md`](dev-environment.md) §"Release by approval"). If the QA view itself is down, the user cuts the tag in the git host's UI.

   **Race note:** if an Executor is mid-flight when the bypass lands, let it complete. Its feature branch was based on pre-bypass `main`, and its QA ran against pre-bypass state; merge `main` into the branch before its PR lands. After the merge, CI on `main` (remote-hosted) or a quick local smoke (local-hosted) re-verifies the combined state. The auto-advance rule already gates the next W-item on that CI being green. If it fails, treat it as a normal red-`main` incident and fix by PR.
4. **Within 24h, Orchestrator runs the refactor pass on the bypass commit** (§"The refactor pass") — the standard mechanism, not a bespoke one. Two outcomes:
   - **Nothing to change, or a change that lands by its own PR after QA** — discipline is restored.
   - **A claim** — the bypass introduced a problem the pass cannot settle. It becomes a cleanup W-item and runs through the normal flow.
5. **Log the bypass in `execution-incidents.md`.** Every bypass is an incident by definition — the process failed to be fast enough to handle a real need. Incidents feed policy improvement.

Bypass is explicit and ugly on purpose. The `[bypass]` tag makes it searchable. The 24h refactor pass is a forcing function. If bypasses are happening more than a few times a quarter, the dispatch pattern isn't fitting the reality and needs policy review.

### Other suspensions

- **Editing this policy** — user approves directly.
- **🔍 spikes** — Orchestrator runs directly per §Mandatory overrides. Not a bypass — spikes are research, not code that ships.
- **Per-project deviations** — live in [`dev_framework_exceptions.md`](../framework_exceptions/dev_framework_exceptions.md), not inline here. If the project needs a sustained variation, record it there with a mechanism; don't fork this doc.
