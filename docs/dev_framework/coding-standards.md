# Coding standards

> **Who loads this doc:** whoever writes the code — the Executor subagent at spawn, the Developer at session start, the Integrator-QA subagent at spawn (batch mode, for its own fix commits) — and the Refactor Developer subagent at spawn, which holds the merged code to it. The Orchestrator and Strategist do NOT carry this file in session-start context. See [`context-management.md`](context-management.md) for the layering rules.
>
> **Fix commits follow the same rules as Executor commits, regardless of who writes them.** In batch mode ([FWADR-016](adrs/fwadr-016-batch-mode-integrator-qa.md)) the Integrator-QA may write fix commits within a W-item's existing acceptance, and the Refactor Developer writes its own after the merge. Those commits are subject to the full discipline below — TDD, no hardcoded lifecycle values, no silent fallbacks, canonical-value grep.

Enforced practices for all agents writing code in this repo. These aren't aspirational — they're the result of real incidents where shortcuts caused silent regressions, lost work, or wasted sessions.

## Test-driven development

**Write the test first, then the implementation.**

The cycle:
1. Write a failing test that captures the acceptance criterion.
2. Write the minimum code to make it pass.
3. Refactor if needed, keeping tests green.

This applies to all W-items with code changes. The Executor subagent's report must include test results — if no tests exist for the changed surface, the Executor writes them as part of the work item.

### What to test

Tests are for **surfaces where silent failure is expensive** — security, money, state corruption, data integrity, input validation. They are not for:

- Proving types are correct — that's `tsc --noEmit` (or your language's type checker).
- Guarding against hypothetical future deletions.
- Snapshotting generated output.

### When bugs get through

A test lands **alongside the fix** — not retroactively across the whole module. Test debt is tracked explicitly, not hidden in coverage reports.

### Test layout

Tests live **collocated** with source — `src/foo/bar.ts` → `src/foo/bar.test.ts`. No `__tests__/` directories.

### Test tiers and the CI gate

Every test declares its tier with a marker the project's test runner supports (a pytest marker, a jest project or tag, a Go build tag, a directory per tier). A test with no tier fails collection.

- **Tier 1** — fast, deterministic, no database, no network. The CI gate, alongside type checking; a red Tier 1 test blocks deploy.
- **Tier 2** — needs the database or another service. Never runs in CI: it runs on the dev site after each deploy, in the dev harness.
- **Tier 3** — slow, end-to-end, browser-driven. Runs on dev, on demand or nightly.

**The fast tier stays fast, by a hard limit.** From a merge to the work live on dev
(Tier 1, the build, the deploy and the harness's run) is 15 minutes at most, set as the
pipeline's timeout in the CI configuration: over it, the pipeline fails. The user: "if a
deploy takes longer than 15 minutes i consider the fast tier as failing." The way back
under it is fewer and faster Tier 1 tests, never a longer limit.

**Tests prove function; they are not counted.** Test what a user or a caller can
observe, not how the code is arranged inside. The Refactor Developer trims each
item's tests to targeted proof after the merge (on a Paperclip board:
[`paperclip-refactor.md`](paperclip-refactor.md)).

CI never starts a database and never reaches one. Full rule, the harness page and the definition of done: [`dev-environment.md`](dev-environment.md) §"Test tiers and the dev harness" ([FWADR-037](adrs/fwadr-037-ci-runner-topology.md)).

```bash
# CI runs these in order — all must pass. {{test_command}} selects Tier 1 only.
{{typecheck_command}} && {{test_command}}
```

## No hardcoded values with a lifecycle

**Never inline a value that duplicates information from a canonical source.** It will drift silently across sessions.

Values with a lifecycle include: version strings, domain names, IP addresses, container names, registry URLs, infrastructure paths, org names, credential fallbacks.

### The pattern

Bad:
```typescript
const imageVersion = "1.2.0";  // duplicates capabilities.yaml
const domain = `${name}.draglabs.com`;  // duplicates ROOT_DOMAIN env var
const dbUrl = process.env.DATABASE_URL || "postgres://postgres:postgres@localhost:5432/mydb";  // silent fallback
```

Good:
```typescript
const imageVersion = getDefaultImageVersion();  // reads from canonical source
const domain = `${name}.${process.env.ROOT_DOMAIN}`;  // env var
const dbUrl = requireEnv("DATABASE_URL");  // fails loudly if missing
```

### Why this matters

Session 1 introduces a literal. Session N bumps the canonical source but only touches files it's actively working on. The stale literal drifts silently because context window pressure means earlier sessions' details are compacted away by the time the source of truth changes.

### Enforcement

When introducing any value that might change independently of the file it's in, read it from its source. **When bumping a canonical value, `git grep` the old value across the full codebase before committing.**

### Feature flags

Work that is merged but not yet accepted by the stakeholder sits behind a feature flag
([FWADR-045](adrs/fwadr-045-feature-flags-two-qa-rounds.md)). Required of every item,
on a Paperclip board and in a local session
([FWADR-049](adrs/fwadr-049-local-cycle-qa-then-refactor.md)), unless the item says
`flag: none`. Locally, unflaggable work merges without one; the builder says why. A flag takes one of two forms:

- **A project with a dev environment: one setting per environment,** required, with no
  default (`FEATURE_FLAGS`: `on` in dev, `off` in production). Not one setting per flag:
  a new flag must never wait for someone to edit an env file. One image serves both
  environments: a client asks the server which flags are on.
- **An app with no dev instance: each flag is a soft switch,** turned on and off on the
  running app, with no deploy and no restart, by whoever administers the app. It ships
  off. It exists so that a feature that breaks the program when switched on can be
  switched back off.

In both forms:

- **Every flag is declared in one list in the code,** with the ticket that added it and
  the date. A name that is not on the list is an error, never "off".
- **Both states are tested.** Off, the product behaves as it did before the change.
- **Migrations are not behind a flag:** they are additive and safe with the feature off.
- **A flag is removed, not left on:** in a change of its own, after the stakeholder's
  acceptance. On a board, as the board's documents say; in a local session, by the
  refactor pass, last, once QA has passed. The dev harness reports every flag older
  than 30 days.
- **No flag** on a fix to a feature that is already live, on CI or on infrastructure,
  and only when the ticket says `flag: none`.

### Environment variables

- **No silent fallbacks.** If an env var is required, throw at startup if it's missing. `process.env.FOO || "default"` is almost always wrong for infrastructure values.
- **Document every env var** in `.env.example` with its purpose and an example value — in **at most two comment lines** directly above it. Longer explanation lives in the ADR or doc the comment names, never in the file; a wall of comments makes an env file unreadable. Same rule for every env-style file (`.env*`, `*.env`, compose YAML). `scripts/check-env-comments.sh` fails on any longer comment run.
- **Dev vs prod:** If a value legitimately differs between environments, use an env var. If it's the same everywhere, use a constant with a comment pointing to why.

## Docs-first workflow

**Before implementing any architectural addition, update the planning docs first.**

The order:
1. Update planning docs to reflect the decision.
2. Commit the doc changes.
3. Only then implement code.

### Why

The planning docs are the source of truth. Shipping code ahead of docs produces a split-brain where the code works but the plan doesn't mention it. Every new session starts by reading the docs — if the docs are stale, the session starts with wrong assumptions.

### What counts as an architectural addition

- New tool, MCP server, or runtime component
- New database table or schema change
- New API route or endpoint
- New service or container
- Change to the deployment pipeline
- New env var that affects behavior

For pure implementation work within an existing design, update docs only if the implementation reveals something the design didn't anticipate.

## Fail loudly, never silently

Code should fail with a clear error rather than silently doing the wrong thing.

- **Missing config:** throw at startup, not at first use.
- **Invalid input:** reject at the boundary (zod, schema validation), not deep in business logic.
- **Unexpected state:** throw or return an error, not a default value that hides the problem.

The worst class of bug is one where the system appears to work but is silently wrong. Every fallback and default is a potential silent failure mode. Prefer explicit errors over graceful degradation for infrastructure values.

## The refactor pass

The standards are held twice: by whoever writes the code, and once more, after the item has merged and passed QA, by a fresh **Refactor Developer** subagent ([`templates/refactor-developer-brief.md`](templates/refactor-developer-brief.md), [FWADR-049](adrs/fwadr-049-local-cycle-qa-then-refactor.md)), spawned by the Orchestrator or the Developer. QA reads no code. The Refactor Developer reads the item's whole diff once and asks:

1. **Canonical alignment** — does the code match the plan + architecture docs?
2. **Coding standards** — TDD, no hardcoded lifecycle values, no silent fallbacks.
3. **Hidden assumptions** — undocumented invariants?
4. **Edge cases** — what inputs/scenarios could break this?
5. **Scope creep** — anything outside the item's `touches` (`scripts/check-touches.sh`)?

It decides on every finding before it changes anything. A finding is:

- **Declined** — the expected end for most: a preference no standard asks for, an edge case the product never meets.
- **Fixed** — it changes the code itself and trims the builder's tests.
- **Reported as `doc-conflict`** — the code follows the user's instruction and an accepted ADR says otherwise. The ADR is rewritten, not the code ([FWADR-027](adrs/fwadr-027-living-architecture.md)).
- **Claimed** — what it cannot settle (a wrong approach, a change of scope, a doc that must change) becomes a claim for a new W-item.

Last, in a commit of its own, it removes the item's feature flag. Its PR lands after QA runs again on what it touched, with the feature now on; only a `flag: none` item with nothing to change opens no PR. It sends nothing back to the builder and never reverts a merged item.

## Execution incidents

When a process violation or briefing error causes lost work, wasted execution, or a false conclusion, document it in `docs/framework_exceptions/execution-incidents.md` with:

- **When** it happened
- **What** went wrong
- **Root cause** — why it happened
- **Impact** — time/work lost
- **Fix** — policy change to prevent recurrence

Incidents are how the process improves. Every incident should produce a policy fix so it doesn't repeat.
