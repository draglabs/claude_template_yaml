# FWADR-044: No slot server: work is checked on dev after it merges

**Status:** withdrawn
**Date:** 2026-12-04
**Deciders:** user (framework author) + Template Developer
**Piloted in:** none. The merge-first cycle it rests on runs on two projects' boards ([FWADR-045](fwadr-045-feature-flags-two-qa-rounds.md)).

## Context

A slot server would give each ticket a short-lived copy of the app on a shared server: a
builder asks a supervisor for a blank, seeded runtime, deploys its branch there, and the
work is tried before it merges. It protects dev from an unmerged branch.

The framework merges first. A builder builds behind a feature flag, tests its own work
and merges; every practical check happens on dev, which deploys `main`
([FWADR-045](fwadr-045-feature-flags-two-qa-rounds.md) on a board,
[FWADR-049](fwadr-049-local-cycle-qa-then-refactor.md) in a local session). Nothing is
left for a slot to hold apart.

The user: "does the way we are merging quickly to dev, and testing with QA agent right on
dev make the slots server ... obsolete? ... If the agent just works the code on a branch,
merges to main and the act of merging to main triggers a streamlined CI to dev, then the
QA agent can just check its work on dev... worst case what? they break dev? best case we
have a much faster evolving codebase". And for high-risk work: "My instinct is yes, even
in high risk situations... its better to have lots of smaller merges to main and a shared
dev environment than lots of spinups and spindowns... its faster and ensures all teams
are working the code that is moving together."

## Decision

1. **There is no slot server in the process.** No role requests, uses or waits for a
   per-ticket copy of the app on a shared server.
2. **A builder tests its own work on its branch:** the project's tests, and the app run
   in its own workspace where the project can do that with no shared server.
3. **It merges behind its flag on green CI, and the practical check is on dev** after
   the deploy of `main`: the QA subagent, the founder or the user.
4. **A broken dev is fixed before anything else merges.** Whoever's merge broke it fixes
   it forward first; other merges wait.
5. **Dev is cheap to rebuild.** Its database can be recreated from migrations plus seed,
   so a bad migration costs a rebuild, not data. Rules 4 and 5 are specified in
   [`dev-environment.md`](../dev-environment.md) §"Dev is shared: two rules".
6. **The `slot_supervisor/` code in this repo, and any running install, are removed when
   no project runs on them.** The Template Developer removes them.
7. **Slots on a developer's own machine are a different thing and stay**
   ([FWADR-019](fwadr-019-dev-slots-and-deploy-stubs.md)).

## Honest ceiling

- **A broken dev blocks everyone** until it is fixed.
- **A bad migration lands on dev's database, and a flag does not guard it.** The answer
  is the rebuild.
- **The builder's first real run of the app may be on dev,** where the project cannot run
  in a workspace.
- **Rules 4 and 5 are English only.** No check stops a merge while dev is broken, and
  none proves a project's dev database rebuilds.

## Alternatives considered

- **Keep slots as an optional tool:** rejected. A tool that is rarely used rots, and
  each project still pays for a template and a server to keep it.
- **Keep slots as a step before the merge:** rejected. It is a spin-up and a spin-down
  per ticket, and it keeps teams on copies that drift apart from the code moving on
  `main`.
- **Keep slots for high-risk work only:** rejected by the user, quoted above; high-risk
  work goes in as smaller merges behind a flag.
