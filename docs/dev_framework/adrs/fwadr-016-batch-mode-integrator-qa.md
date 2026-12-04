# FWADR-016: No batch mode: every item is parallel unless truly blocked

**Status:** withdrawn
**Date:** 2026-12-04
**Deciders:** user (framework author) + Template Developer

## Context

A batch mode is a second way to dispatch: the plan marks some W-items `parallel-safe`, the Orchestrator runs those together, and one integrating agent (an Integrator-QA) pulls their branches onto a batch branch, resolves the conflicts between them, and hands back one PR. Its job is to keep concurrent items from colliding. Everything not marked runs one at a time.

Items already overlap without it ([FWADR-049](fwadr-049-local-cycle-qa-then-refactor.md) decision 8a). Each item lands by its own PR, and a branch that conflicts with a moved `main` goes back to the agent that built it, which merges `main` in, resolves, re-runs its tests and pushes. With every branch resolving its own conflicts at merge, an integrating agent has nothing left to integrate, and a marking that says which items may run together has nothing left to gate.

The user: "The whole point is to promote overlapping work! there is no waiting, merge conflicts are expected and resolved last. By the merging agent, pulling, resolving, and then pushing to main."

Asked whether a separate batch mode and the `parallel-safe` marking have a job: "parallel safe markers were more about work that stacks. like in cases where you need to 'build a ladder to get onto the roof' some tickets block others... however normally speaking everything is parallel safe unless they are TRULY blocking."

## Decision

1. **Every W-item is parallel by default. Only a true dependency orders items,** and it is written in the plan's `Blocked by` column: item B cannot be built until item A's code is on `main` (the ladder before the roof). Sharing files, touching the same area, or "it would be tidier after" is not a block. Such items overlap, and the conflict is resolved at merge by the landing branch's own agent.
2. **There is one dispatch mode.** W-items carry no `parallel-safe` or `parallel-safe-considered` field, there is no batch, and there is no Integrator-QA role. An item may start when every item in its `Blocked by` column is `merged` or later, about three Executors at once, and each branch lands by its own PR ([`session-policy.md`](../session-policy.md) §"Tiered execution pattern").
3. **The Strategist blocks only for a true block.** When writing a plan it puts an item in `Blocked by` only when the item cannot start without the other's code. When unsure, it leaves the item unblocked. A block is the exception and says why in a word or two ([`execution-plans/README.md`](../../execution-plans/README.md) §"Index fields").

## Honest ceiling

- **A conflict costs a continuation.** The agent that owns the conflicting branch is continued to merge `main` in and re-run its tests. Overlap buys elapsed time and pays for it in those continuations.
- **"Truly blocking" is the Strategist's judgment,** and the rule is English-only: no script can tell a real dependency from a preference. A missed block shows as an Executor that returns stumped because the code it needs is not on `main`; a needless block shows as an item that waited for nothing.
- **Three or more items changing one file conflict in sequence.** Each landing moves `main` under the others, so the last branch resolves against all the earlier ones. Nothing detects this ahead of time; the plan's shape is the only lever.

## Alternatives considered

1. **Keep batch mode beside overlapping items.** Rejected: two ways to run concurrent work, one of them with its own role, brief, branch and verdicts, for a job the landing branch's agent already does.
2. **Keep `parallel-safe` as an advisory marking.** Rejected: a field nothing reads goes stale, and a default of "not safe" says the opposite of the rule. The one fact that orders items already has a home in `Blocked by`.
3. **Block items that share files.** Rejected: that is waiting to avoid a conflict, and conflicts are expected and resolved last.
4. **A mechanical overlap check at dispatch.** Rejected: it would find shared files, which are not a block, and cannot find a true dependency, which is.
