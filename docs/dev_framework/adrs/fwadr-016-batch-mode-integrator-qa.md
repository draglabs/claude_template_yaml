# FWADR-016: Batch-mode peer dispatch with Integrator-QA

**Status:** accepted
**Date:** 2026-04-24
**Deciders:** David (template author), Template Developer session

## Context

Per-task peer dispatch (FWADR-013) runs three subagents per W-item — an Executor (build tier), a QA subagent (work tier) and a top-tier code-review pass — plus any retries. Practical cost observed in an adopting project: a 4-hour session burned through Claude Pro 20× weekly usage. The dominant cost pattern was **parallelism gap** — long sequences of small independent W-items running back-to-back, each paying a full per-task top-tier call even though the items had no dependencies on each other.

The existing `session-policy.md` §"Mandatory overrides" permits parallel execution of dependency-independent W-items up to ~3 concurrent. Run each with its own peer chain and correctness is preserved, but nothing is saved on top-tier spend — 3 parallel W-items still means 3 top-tier calls, and nobody holds the three branches together when they merge. The framework needs a mechanism for integrating independent work in one context and amortizing the top-tier work across it.

Secondary cost pattern: retries. Each failed gate → Executor fix cycle → the gate again stacks fast. For items whose first-pass Executor consistently missed the bar, effective cost climbed to 4–6 calls per W-item.

## Decision

Add **batch mode** to peer dispatch, alongside the existing per-task mode. Batch mode is opt-in per W-item via a plan-time `Parallel-safe` field set by the Strategist. When a parallel-safe batch is dispatched:

- **Executors** run concurrently as under FWADR-013 (one worktree each, Sonnet).
- **A single Integrator-QA** call (top tier, long context) at the end of the batch integrates it for one merge. The Integrator-QA pulls all branches behind the items' feature flags, handles integration (including merge-conflict resolution), runs a first-pass scan for high-profile issues, then the full test suite (Playwright if enabled) as its self-test of the integration, and fixes within acceptance what that finds.
- **The practical QA runs on the merged batch:** once the Orchestrator has merged the batch PR, it spawns a QA subagent on what `main` deployed ([`qa-brief.md`](../templates/qa-brief.md)). A fail is fixed forward by a new PR.
- **The code is reviewed once, after that QA passes:** the Orchestrator spawns **one** Refactor Developer pass over the whole batch, which removes the batch's flags ([FWADR-049](fwadr-049-local-cycle-qa-then-refactor.md), [`refactor-developer-brief.md`](../templates/refactor-developer-brief.md)). The Integrator-QA carries no practical QA and no code review.
- **Sequential (parallel-safe: false) W-items keep the per-task chain** from FWADR-013: Executor, merge, QA subagent, Refactor Developer. Batch mode is an added mode, not a replacement. FWADR-013 is extended, not superseded.

### Integrator-QA behavior

1. **First pass — high-profile issue scan.** Architectural violation, locked-decision collision, security-sensitive surface, scope visibly outside acceptance criteria. If a red flag hits and Integrator confidence in fix is <80% → raise to the user immediately as a **feature integration failure**. Do not proceed to deep work. This is an early-bailout gate to avoid sinking Opus compute into a batch the user needs to re-scope anyway.
2. **Deep pass:** pull all branches, resolve merges (including conflict resolution) with every item still behind its flag, and run the full test suite on the integrated state. That is the batch's self-test and its gate to `main`. It judges no code quality and no style, and it does not try the features in practice.
3. **Fix authority within acceptance.** Integrator may write commits to address what the tests find **within the W-item's existing acceptance criteria**. Integrator-fix commits follow the same discipline as Executor commits: TDD (test-first), no hardcoded lifecycle values, no silent fallbacks, loud failures. Batch mode is not a quiet bypass of `coding-standards.md`. If the fix cannot be performed within acceptance, Integrator does not change scope — see claim path.
4. **Scope-change path (claim):** if a fix would require stepping outside acceptance (change a locked decision, alter acceptance criteria, reshape the W-item), Integrator does NOT make the change. Instead:
   - **≥80% confident in the proposed change** → file an **integration claim** inline on the active execution plan; the Strategist triages with the user asynchronously. Named W-items are held from merging pending resolution; other W-items (in this batch or others) proceed.
   - **<80% confident** → surface to the user immediately as a feature integration failure.
5. **All green:** the batch lands on `main` by one PR, which the Orchestrator merges. The Orchestrator then spawns a QA subagent on the merged batch — does each item work and present as it says, alone and together with the others — and, after that QA passes, the one Refactor Developer pass over the batch. The items stay `merged` until that pass has finished, and are `done` after it.

### Executor brief changes

Executors in batch mode own first-pass quality more aggressively — their work is integrated with the rest of the batch before anyone tries it. Executor must:

- Write tests first (TDD unchanged).
- **Run its own unit / integration tests** inside the worktree before returning. Report results in the PASS shape.
- **Run a final code-quality self-check** against `coding-standards.md`: TDD, no hardcoded lifecycle values, no silent fallbacks, grep-for-canonical-value-drift. Report results in the PASS shape.
- **Do NOT start a live dev server inside the worktree.** Three concurrent Executors each spinning a dev server on default ports would collide. Live/Playwright testing belongs to Integrator-QA, which runs after all Executors in the batch return. Port discipline is mechanical, not aspirational.

### Integration claim

- **Artifact location:** under FWADR-017's folder structure, claims live in `claims.md` inside the plan folder (`docs/execution-plans/<plan>/claims.md`). Under the pre-FWADR-017 single-file layout, claims live inline on the active plan file under a `## Integration claims` section. Both layouts use the same shape and triage protocol; only the file location differs. The Orchestrator's STEP 0 PRELUDE format detection (orchestrator-bootstrap.md) resolves the path; the Integrator brief's `CLAIMS_PATH` field carries it.
- **Shape:**
  ```markdown
  ### IC-NNN — YYYY-MM-DD — {{W-id(s)}} — {{short title}}

  **Filed by:** Integrator-QA, batch <ids>
  **Confidence:** <pct>
  **Proposed scope change:** <what Integrator wants to do but won't do unilaterally>
  **Why:** <what forced the proposal — test failing for X, acceptance ambiguous on Y>
  **Blocks:** <W-item ids whose merge is held pending resolution>
  ```
- **Status linkage (FWADR-017):** under the folder layout, filing a claim atomically flips named W-items to `held` on the index (one commit, both files). Disposition (`approve`/`modify`/`reject`) atomically moves the claim to Resolved AND flips Status (`held → in_progress` for approve/modify; `held → blocked` for reject). The pre-FWADR-017 layout keeps named items at `in_progress` with a Notes line; the new `held` state replaces that convention so the Status field stops misleading.
- **Blocking semantics:** an open claim blocks **only the named W-items** from merging. Other W-items in the batch that aren't named proceed normally. Other batches, sequential work, and the Orchestrator's forward progress are not blocked.
- **Triage:** the Strategist reviews open claims on a cadence similar to `process-exceptions.md` — at phase boundaries and on demand. Resolution loops in the user. No autonomous resolution by the Strategist — claims exist because the Integrator refused to make a scope decision without authorization.

### Parallel-safe is Strategist judgment, not Touches-disjointness

Two items with disjoint `Touches` lists can still conflict on: `package.json`, lockfiles, shared config, schema, route registries, migration ordering, refactor-of-a-callee, test fixtures. The framework does NOT auto-derive `parallel-safe` from `Touches`. The Strategist sets the field explicitly at plan time, with a "considered factors" line in the W-item's Notes explaining what shared surfaces were evaluated. Mechanizing the decision would produce mid-batch merge corruption on the first refactor that touches a shared dependency.

### Migration default

Existing adopter plans predate this ADR — their W-items have no `Parallel-safe` field. On first sync, the Orchestrator treats missing-field as `parallel-safe: false` (current per-task behavior retained). Strategists backfill the field when they decide to use batch mode for a given plan. No plan breaks at sync time.

## Consequences

**What this buys:**

- **Top-tier amortization.** A 3-item batch pays 1 Integrator call and 1 Refactor Developer pass instead of 3 per-item chains. Loading `coding-standards.md` and the plan is paid once per batch, not N times. The batched context holds all N diffs simultaneously — one context is cheaper than N separate context builds.
- **Integration faults fixed in place.** The Integrator fixes within acceptance what the integrated test suite finds, so a fault that only appears when the items meet never bounces back to an Executor. A QA `fail` on the merged batch is fixed forward by an Executor, as under per-task mode.
- **User-gate frequency.** Under per-task mode, retry-cap exhaustion and stumped returns both escalate to the user. Under batch mode, integration issues get fixed inline; true escalations (scope changes) route to async claims that resolve on the Strategist's cadence. The Orchestrator runs closer to continuously between real user gates (phase exit, integration failure, claims requiring user disposition).

**What this costs:**

- **Top-tier long-context spend per batch.** Individually large, but the amortized per-W-item cost is lower than 3 per-item chains on the same N items.
- **Larger blast radius on Integrator failure.** When the Integrator can't resolve a batch, all N items stall (or named items stall if only some are claimed). Under per-task mode, a stumped item stalled only itself. Mitigated by the first-pass high-profile scan (fail fast before sinking compute) and by the batching cap (~3, same as FWADR-013's parallel cap) — a stuck batch is a stuck 3-way, not a stuck 12-way.
- **Two modes to maintain.** Sequential (parallel-safe: false) keeps per-task peer chain; parallel (parallel-safe: true) uses batch mode. The Orchestrator bootstrap, `session-policy.md`, and brief templates all document both paths. Documentation weight goes up; the per-mode enforcement stays separate and verifiable.
- **Strategist judgment load at plan time.** `Parallel-safe` is a new field and requires real reasoning about shared surfaces. A hasty "true" on a W-item that touches `package.json` is a landmine. The Strategist brief names the risk explicitly and requires a "considered factors" line.

**What this does NOT do:**

- **Does not remove per-task mode.** Sequential W-items (`parallel-safe: false`, or dependency chains) still run under FWADR-013's Executor → merge → QA subagent → Refactor Developer chain. This ADR adds a mode; it does not retire the default.
- **Does not change Orchestrator's role or read surface.** Orchestrator still dispatches and merges; still does not open diffs. The Integrator-QA is a new peer under the Orchestrator, not a replacement for it.
- **Does not change phase-exit QA or post-promotion QA.** Those are live-environment passes against `{{sub}}.dev.{{website}}.com` or production URLs. Unchanged under this ADR. `qa-brief.md` serves those two contexts in both modes; its per-W-item (post-merge) context covers one item in sequential mode and the merged batch in batch mode, and its after-a-refactor-pass context applies to both.
- **Does not put a code review or a practical QA in front of the merge.** The Integrator-QA integrates and tests; QA runs on the merged batch; the Refactor Developer reviews after QA passes, and acts.
- **Does not grant Integrator-QA scope-change authority.** Every scope change routes through a claim. The Integrator is a fix-within-acceptance agent; scope decisions stay with the Strategist + user.

## Alternatives considered

1. **Lower the code-review tier on XS/S.** Cheaper, but doesn't amortize — still one review call per W-item. Doesn't close the retry-loop cost either. Kept as a potential future tuning on top of this ADR, not a replacement.
2. **Run a QA subagent per item AND one on the merged batch.** Adds cost rather than reducing it. Rejected.
3. **Keep a code review inside the Integrator-QA.** Rejected ([FWADR-049](fwadr-049-local-cycle-qa-then-refactor.md)): it puts a judgment on the diff between a working batch and `main`. One Refactor Developer pass after the merged batch has passed QA reads the same diffs once and acts.
4. **Batch over a whole phase, not ~3-item sub-batches.** Cheaper per item but one stuck Integrator freezes the entire phase. Blast radius outweighs cost. Rejected.
5. **Auto-derive `Parallel-safe` from `Touches` disjointness.** Rejected — shared surfaces (package.json, migrations, route registries) don't show up in `Touches`. The Strategist's judgment is the source of truth.
6. **Executor self-merge as a fast path.** Rejected — merge-conflict resolution in Sonnet context is where subtle bugs ship. Centralizing merge authority with the top-tier long-context Integrator (which already holds the batch's context) is cleaner.
7. **Integrator with broad scope-change authority.** Rejected — silently bypasses the docs-before-code rule in CLAUDE.md. Claims route scope changes through the Strategist+user gate.

## Acceptance criteria for the shipping PR

- `docs/execution-plans/README.md` defines the `Parallel-safe` field and the integration-claim section + shape.
- `docs/dev_framework/session-policy.md` §"Batch mode" exists and cross-references FWADR-013 for per-task mode.
- `docs/dev_framework/templates/executor-brief.md` includes the run-own-tests step, the self-check step, and the explicit "no live dev server in the worktree" rule.
- `docs/dev_framework/templates/integrator-qa-brief.md` exists with first-pass, deep-pass (integration + tests), fix-within-acceptance, and claim-filing sections, and carries no practical QA and no code review.
- `docs/dev_framework/templates/refactor-developer-brief.md` says that in batch mode one pass covers the whole batch.
- `docs/dev_framework/templates/qa-brief.md` serves the phase-exit and post-promotion contexts; says that in batch mode one per-W-item (post-merge) pass covers the merged batch.
- `docs/dev_framework/templates/orchestrator-bootstrap.md` has explicit STEPs for batch dispatch, Integrator-QA call, QA on the merged batch, the batch's refactor pass, and claim handling.
- `docs/dev_framework/strategist.md` documents `Parallel-safe` discipline ("considered factors" line required) and claim triage.
- `docs/dev_framework/coding-standards.md` §"Who writes code" names Integrator-QA as subject to the same rules as Executor commits.
- `docs/dev_framework/context-management.md` Layer 2 lists `integrator-qa-brief.md`.
- `docs/dev_framework/dev_framework.md` agent-stack diagram reflects batch mode as an added path.
- Missing `Parallel-safe` field on an existing adopter plan is treated as `false` by the Orchestrator at bootstrap. Documented in `execution-plans/README.md` and in this ADR.
