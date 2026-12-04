# FWADR-049: A local session builds behind a flag, merges, tests the feature on dev, then reviews the code once

**Status:** accepted; not yet run on any item
**Date:** 2026-12-03
**Deciders:** user (framework author) + Template Developer
**Piloted in:** none yet. The cycle is the board's ([FWADR-045](fwadr-045-feature-flags-two-qa-rounds.md)), which two projects run.

## Context

A local session reviewed code before anything merged. In Orchestrator mode a Reviewer read
every diff and sent it back, up to two or three times, and a practical test ran only for
large or marked items. In Developer mode a Reviewer subagent gated the PR
([FWADR-018](fwadr-018-developer-role.md)). The board does it the other way round
(FWADR-045): the builder builds behind a feature flag, tests its own work and merges; the
founder checks on dev that the feature works; one agent then reviews the code once and
acts on what it finds.

On the QA service built in this repo under the old cycle, items went back for two and
three review rounds before the user saw anything, and the fault that mattered most (a fix
that passed its tests and would not have worked in a browser) was found by the practical
test, not by the review.

The user (2026-12-03): "we should adapt the board cycle for local sessions with one
modification. when it's orchestrator, orchestrator does the QA instead of me, and passes
it off to refactor dev. when its parallel dev, i do the QA approve and parallel dev
passes it off to refactor dev." And: "I especially like how this is moving code review
OUT of QA... QA agent will run as a subagent focused on practical testing (does the
feature work/present as intended)". And on the order: "the coder agent codes up the
feature and merges it to main behind feature flag. Then QA dev does its review... that
way it can be easy to do the functional review right on the dev server which is going to
get the main branch almost instantly in most cases."

## Decision

1. **One order for every W-item:** build behind a feature flag and self-test → merge to
   `main` → practical QA on what `main` deployed → one refactor pass. Specified in
   [`session-policy.md`](../session-policy.md) and [`developer.md`](../developer.md).
2. **The builder builds behind a feature flag,** on in dev and off in production
   ([`coding-standards.md`](../coding-standards.md) §"Feature flags"), unless the item
   says `flag: none` or the work cannot be flagged. The user: "If it cannot be flagged,
   no problem just merge to main and test." The builder then says why in its return and
   the item goes on unflagged; it is not a reason to stop.
3. **The builder tests its own work, and that is the gate to `main`.** Two questions,
   answered with evidence: do the tests show it works, and did I run it and see it work.
   With that and CI green the item merges: the Orchestrator merges in Orchestrator mode,
   the Developer merges its own PR in Developer mode. Nobody is offered the PR first and
   no plan needs a merge grant. Every change still lands by a PR, which is the record of
   what merged and why ([FWADR-035](fwadr-035-git-flow-mode.md) §"Landing on main"); the
   user is told with its link.
4. **QA is practical, reads no code, and happens on dev.** Does the feature work and
   present as the item says: try what the acceptance criteria say, try to break it, bring
   the commands, output and screenshots. Where the project's dev deploys `main`, QA waits
   for the deploy and tests there. It judges no diff and no style. Every item gets it;
   an item with nothing to run says so in one line.
4a. **An app with no dev instance ships its flag as a soft switch.** The user: "if the
   app does not have a dev instance like the qa application we are working on then it
   can just ship the feature flag in as a soft switch. It loads it up, switches it on,
   and works it. Only reason is that if switching it on breaks the program it can switch
   it back off." The switch is changed on the running app, with no deploy and no
   restart, and a feature ships switched off. QA runs `main`, switches the feature on
   and works it. On the app's one running instance, whoever installs a release switches
   the feature on after the install and off again if it breaks.
5. **Who answers for QA.** In Orchestrator mode the Orchestrator does, in the user's
   place: it spawns a fresh **QA subagent** to do the pass and decides from the evidence.
   The Orchestrator does not test with its own hands: it dispatched the work, and its
   session must stay small. In Developer mode the user does.
6. **A QA fail is fixed forward.** The findings go back to the builder, which fixes them
   by a new PR to `main`; the flag keeps the unfinished feature off in production
   meanwhile. Each fix counts against the item's retries. At the cap the item is
   `blocked` with its flag off. With QA on every item, the ⚠️ marker only raises the
   retry cap, and 🧪 means the feature must be run live: "nothing to run" is not accepted.
7. **The code is reviewed once, after QA passes, by a refactor developer that acts.** A
   fresh subagent reads the item's whole diff against the canonical docs and the coding
   standards, decides per finding before it changes anything and is expected to decline
   most, fixes what it keeps, and trims the tests the builder left. It also runs the
   scope check and says where code and docs disagree. It sends nothing back to the
   builder. There is no Reviewer and no review gate before a merge. Its review is also
   the item's security review: QA asks whether the feature works, and nobody else
   attacks it. The user: "the security review is on the refactor dev, unless the ticket
   itself was a security ticket." A security finding is not declined for being small.
8. **The refactor pass takes the flag out.** QA has passed, so the feature is accepted:
   the pass removes the flag in a commit of its own, last. Its PR lands after QA runs
   again on what it touched, with the feature now on. The refactor developer commits on
   its own branch; whoever spawned it opens the PR. The pass runs straight after QA
   passes. A QA fail on its change goes back to it once;
   a second fail drops everything but the flag's removal, with a note on the plan.
8a. **Items overlap; nothing waits.** An item starts as soon as its dependencies are
   met, while others are in QA or in their refactor pass. The user: "The whole point is to promote overlapping work! there is no waiting, merge conflicts are expected and resolved last. By the merging agent, pulling, resolving, and then pushing to main."
   A branch that conflicts with a moved `main` is brought up to date by the agent that
   owns it (it merges `main` in, resolves, re-runs its tests, pushes) and then lands. A
   broken `main` holds merges, never builds.
9. **What the refactor developer cannot settle goes to the plan,** as a claim for a new
   W-item, filed by whoever spawned it: a wrong approach, a change of scope, a doc that
   must change. It never reverts a merged item on its own.
10. **A release never waits for an item.** Work that has not passed QA and its refactor
    pass ships switched off. No phase exits with an item still `merged`.
11. **Docs before code is checked at dispatch.** An item whose architectural addition has
    no merged doc is not dispatched. The refactor pass reports a `doc-conflict` where the
    code follows a live instruction and an ADR says otherwise
    ([FWADR-027](fwadr-027-living-architecture.md)); the ADR is then rewritten.
12. **Batch mode keeps its integrator.** It integrates the batch behind the items' flags
    and merges; the practical QA runs on the merged batch, and the review it used to
    carry becomes one refactor pass over the batch
    ([FWADR-016](fwadr-016-batch-mode-integrator-qa.md)).

## Mechanisms

| Rule | Where |
|---|---|
| The order, who spawns whom, retries | `session-policy.md` |
| The Developer's two modes | `developer.md` |
| The practical pass | `templates/qa-brief.md` |
| The refactor pass | `templates/refactor-developer-brief.md` |
| Scope | `scripts/check-touches.sh`, run by the refactor developer |
| A refactor pass outstanding | the plan's status column; the Orchestrator's phase-exit check |

## Honest ceiling

- **Nothing has run this way in a local session.** The board's cycle has a person at the
  QA step; here an agent stands in for him in Orchestrator mode.
- **A QA subagent can pass what a person would not.** Its brief asks for evidence; no
  check proves it tried to break anything.
- **Untested and unreviewed code reaches `main` and dev.** The flag keeps it from
  production. An item marked `flag: none` has no such guard: a fault in it is live on dev
  until it is fixed forward, and in production if a release is cut in between.
- **A project with no feature flags** marks every item `flag: none` and carries that
  risk on every item, until it builds the one setting and the list, or the soft switch.
- **A soft switch protects only against what switching on breaks.** A fault in code that
  runs with the feature off, or in a migration, is live at once on an app with no dev.
- **The Orchestrator deciding from evidence is still the session that wanted the item
  done.** The QA subagent is fresh; the decision is not.
- **The scope check and the doc match report after the merge.** A file changed outside
  an item's `touches`, or code that follows a forgotten instruction against an ADR, is
  on `main` when it is found.
- **English-only:** that the refactor developer declines more than it fixes, and that
  QA reads no code.
- **The Template Developer's wording, not the user's:** the Developer merging its own PR
  (3); what the two markers now mean (6); the flag removed by the refactor pass, QA
  again after it, and a twice-failed refactor change
  being dropped (8); a release never waiting (10); the check at dispatch (11); batch
  mode (12).

## Consequences

- A feature reaches `main` and dev after one build, switched off in production. The
  retry loop is driven by whether the feature works on dev, not by findings in the diff.
- Feature flags are part of every local item, as they are on a board.
- The Reviewer role, its brief, its `ship` / `block` verdicts and the block class are
  gone from local sessions. FWADR-018's review gate and
  [FWADR-022](fwadr-022-runtime-recalibration.md)'s routing by block class no longer
  hold; a QA fail routes by whether the same finding came back.
- Local sessions and the board now share one cycle and one vocabulary.
- **Coherence surfaces, all in this change:** this ADR; `session-policy.md`;
  `developer.md`; `coding-standards.md`; `dev_framework.md`; `context-management.md`;
  CLAUDE.md; `execution-plans/README.md`; the briefs in `templates/` (the Reviewer's
  brief is now `refactor-developer-brief.md`); the re-orient hook; FWADR-013, -016,
  -018, -019, -020, -022, -027, -035 to -039; and, for the names only, the board's
  documents and agent files.

## Alternatives considered

- **The Orchestrator tests the feature itself:** simplest, but it grades work it
  dispatched and fills the one session that has to stay small.
- **A standing QA role the user starts as its own session:** most independent, and one
  more session to run and hand work to.
- **Keep the review before the merge and add the practical test for every item:** keeps
  the round trips this decision removes.
