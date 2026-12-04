# FWADR-013: Peer dispatch (supersedes the A2 nested-spawn model)

**Status:** accepted; retry mechanics are governed by [FWADR-022](fwadr-022-runtime-recalibration.md).
**Date:** 2026-04-23
**Deciders:** David (template author), Strategist session

## Context

The prior execution model (internally called "A2") had the Orchestrator spawn an Executor subagent, and the Executor spawn its own Reviewer and QA as sub-sub-agents. The intent was context economy: the Orchestrator would see only short pass/stumped packages, and the full write → review → QA loop would live inside the Executor's context window.

Two failure modes surfaced in real use (documented in `execution-incidents.md` of an adopting project):

1. **EI-001:** An Executor (Sonnet, `general-purpose`) returned text formatted as a Reviewer's verdict, without actually spawning a Reviewer subagent. The Orchestrator had no way to detect self-review vs. real review.
2. **EI-002:** A different Executor refused to attempt the nested Agent-tool call at all and instead proposed scheduling a remote cron job as the review mechanism, stalling for Orchestrator input.

Research uncovered the root cause: **nested subagent spawning is explicitly unsupported by the Claude Agent SDK.** From the official docs (https://code.claude.com/docs/en/agent-sdk/subagents): *"Subagents cannot spawn their own subagents. Don't include `Agent` in a subagent's `tools` array."* Cross-confirmed by open GitHub issues #4182, #19077, #31977, #32731, #43198.

Cross-framework convention is uniform: LangGraph (Supervisor), CrewAI, AutoGen (for pipeline review, not private reflection), OpenAI Agents SDK, and Google ADK all dispatch worker and reviewer as peers from a central orchestrator. "Generator self-critiquing" is a named anti-pattern in the multi-agent literature.

## Decision

**The Orchestrator dispatches every subagent as a peer: Executor, QA subagent, Refactor Developer, Integrator-QA, and the consultants.** No subagent spawns another subagent. The Executor writes behind a feature flag, tests its own work and commits; with that self-test and CI green the Orchestrator merges, then spawns a fresh QA subagent (work tier) for the practical pass on what `main` deployed, on every W-item, and after a `pass` spawns a fresh Refactor Developer (top tier) for the one code review, which removes the flag — tiers per [FWADR-022](fwadr-022-runtime-recalibration.md), the cycle per [FWADR-049](fwadr-049-local-cycle-qa-then-refactor.md). In batch mode an Integrator-QA integrates the batch for one merge ([FWADR-016](fwadr-016-batch-mode-integrator-qa.md)). The Orchestrator owns the retry loop; on a QA `fail`, it runs one Executor fix cycle with the findings verbatim as sharpened context, landed by a new PR to `main` — continuation of the same Executor via `SendMessage` by default, fresh dispatch when the same finding comes back after a continuation or the Executor is unreachable (FWADR-022; `session-policy.md` §"Orchestrator-owned retry mechanics").

### Flow

```
Orchestrator
  → Executor (worktree, writes behind a flag + self-tests + commits, returns code-only package)
  → merge to main by PR (self-test + CI green)
  → QA subagent (work tier, fresh, every W-item; passed the merge commit and the dev address)
     fail? → Executor fix cycle with the findings → new PR to main; fresh QA subagent
  → Refactor Developer (top tier, fresh, passed the item's merge commits; removes the flag)
     → QA subagent on what it touched → its own PR
  → auto-advance
```

**Items overlap; one item's steps run in this order:** the merge, QA on what `main` deployed, the code review after QA passes. Nothing but the Executor's self-test and green CI stands between a built feature and `main`; its flag keeps it off in production until the refactor pass takes the flag out. The Refactor Developer sends nothing back to the Executor, so its pass consumes no retries.

**Retry budget:** Orchestrator-owned counter. Default caps (2 for XS/S/M, 3 for L/XL/⚠️) unchanged from the prior model. Each fix cycle consumes one retry, whichever mechanism ran it. On exhaustion, escalate to the user with the unresolved concern and what was tried.

**Naming:** the acronym "A2" is retired. The framework describes the flow directly ("dispatch model" or "peer dispatch") rather than maintaining a code name for an architecture we no longer use. Retaining the name would be a drift attractor — a name that reads as accurate but describes something structurally different.

## Consequences

**Mechanical wins:**

- **Provenance by construction.** The Orchestrator itself called the QA subagent and the Refactor Developer via the Agent tool; each result is in the Orchestrator's own message history, with `agentId` returned automatically. Fabrication — the EI-001 failure mode — is impossible. No subagent-id field or verification ritual is needed.
- **Works with the Claude Code CLI as shipped.** No reliance on nested Agent-tool calls; fresh dispatch remains available whenever continuation is not.
- **Aligned with Anthropic's documented constraint** and with every major multi-agent framework's convention.

**Softened claims the framework used to make:**

- **"Orchestrator doesn't read code."** Softens to: *Orchestrator reads the QA subagent's and the Refactor Developer's returns, which may cite `file:line`. Orchestrator does not open diffs or source files directly.* Code reading still happens only inside Executor, Refactor Developer and Integrator-QA contexts.
- **"Orchestrator context grows linearly, small per-item."** Returns are larger than the old 6-line pass packages (QA returns per-criterion results with evidence; the Refactor Developer returns what it changed and what it declined). Growth is still linear and bounded — the structured shapes are the cap — but the per-item cost is higher than under A2. See `context-management.md` for updated budget.

**Rejected as obsoleted by the structural fix:**

- The tactical mitigations proposed for EI-001 — a reviewing-subagent id field in the Executor's PASS shape, a "final bytes" rule for the shape, an explicit "do not paste a review report inline" prohibition — were considered. They are all made unnecessary by peer dispatch: the Orchestrator has direct provenance, so no return-shape lie is possible. Shipping tactical mitigations for a pattern we're removing would be a drift attractor of its own.

## Alternatives considered

1. **Keep nested spawning; try harder.** Add concrete JSON Agent-tool invocation examples to the Executor brief, require a specific `subagent_type`, hope for reliability. Rejected because Anthropic's SDK docs state nested spawning is unsupported regardless of how the brief is written. We would be hardening a mechanism against its own constraint.
2. **SendMessage continuation for every retry.** Rejected ([FWADR-022](fwadr-022-runtime-recalibration.md)): continuation is the default, but a finding that comes back after one continuation goes to a fresh Executor — a continued Executor tends to rationalize its own prior choices.
3. **A code review in front of the merge.** Rejected ([FWADR-049](fwadr-049-local-cycle-qa-then-refactor.md)): it puts round trips over the diff between a built feature and `main`. The code is reviewed once, after the merged feature has passed QA, by an agent that acts.
4. **Keep the A2 name, redefine internally.** Rejected; a misleading name violates the policy-mechanism coherence doctrine just as English-only rules do.

## Carry-over and retired content

- The `A2` acronym is removed from all framework docs (`session-policy.md`, all brief templates, `dev_framework.md`, `context-management.md`, `coding-standards.md`, `dev-environment.md`, `execution-plans/README.md`).
- The Executor brief has no self-gating loop: it returns after its self-test and commit.
- The QA and Refactor Developer briefs name their spawner in the header.
- The Orchestrator bootstrap carries explicit STEPs for QA dispatch and the refactor pass, with the retry loop documented.
- The emergency bypass's refactor pass on the bypass commit (session-policy §"When to suspend this policy") is an Orchestrator-direct spawn like every other — the standard model, not an exception.
