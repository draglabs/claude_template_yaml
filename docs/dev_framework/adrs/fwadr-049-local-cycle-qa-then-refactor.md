# FWADR-049: A local session builds, tests the feature in practice, merges, then reviews the code once

**Status:** accepted; not yet run on any item
**Date:** 2026-12-03
**Deciders:** user (framework author) + Template Developer
**Piloted in:** none yet. The cycle is the board's ([FWADR-045](fwadr-045-feature-flags-two-qa-rounds.md)), which two projects run.

## Context

A local session reviewed code before anything merged. In Orchestrator mode a Reviewer read
every diff and sent it back, up to two or three times, and a practical test ran only for
large or marked items. In Developer mode a Reviewer subagent gated the PR
([FWADR-018](fwadr-018-developer-role.md)). The board does it the other way round
(FWADR-045): the builder builds and tests its own work, the founder checks that the
feature works, and one agent then reviews the code once and acts on what it finds.

On the QA service built in this repo under the old cycle, items went back for two and
three review rounds before the user saw anything, and the fault that mattered most (a fix
that passed its tests and would not have worked in a browser) was found by the practical
test, not by the review.

The user (2026-12-03): "we should adapt the board cycle for local sessions with one
modification. when it's orchestrator, orchestrator does the QA instead of me, and passes
it off to refactor dev. when its parallel dev, i do the QA approve and parallel dev
passes it off to refactor dev." And: "I especially like how this is moving code review
OUT of QA... the feature will be built fast, QA agent will run as a subagent focused on
practical testing (does the feature work/present as intended) if pass, merge to main,
run refactor dev."

## Decision

1. **One order for every W-item:** build and self-test → practical QA → merge to `main`
   → one refactor pass. Specified in [`session-policy.md`](../session-policy.md) and
   [`developer.md`](../developer.md).
2. **The builder tests its own work before it hands over.** Two questions, answered with
   evidence: do the tests show it works, and did I run it and see it work.
3. **QA is practical and reads no code.** Does the feature work and present as the item
   says: run it, try what the acceptance criteria say, try to break it, bring the
   commands, output and screenshots. It judges no diff and no style. Every item gets it;
   an item with nothing to run says so in one line.
4. **Who answers for QA.** In Orchestrator mode the Orchestrator does, in the user's
   place: it spawns a fresh **QA subagent** to do the pass and decides from the evidence.
   The Orchestrator does not test with its own hands: it dispatched the work, and its
   session must stay small. In Developer mode the user does, as before.
5. **A QA pass merges.** A QA fail goes back to the builder with the findings and counts
   against the item's retries. Nothing else stands between a passing feature and `main`.
   With QA on every item, the ⚠️ marker only raises the retry cap, and 🧪 means the
   feature must be run live: "nothing to run" is not accepted for it.
6. **The code is reviewed once, after the merge, by a refactor developer that acts.** A
   fresh subagent reads the item's whole diff against the canonical docs and the coding
   standards, decides per finding before it changes anything and is expected to decline
   most, fixes what it keeps, and trims the tests the builder left. It also runs the
   scope check and says where code and docs disagree. It sends nothing back to the
   builder. There is no Reviewer and no review gate before a merge.
7. **The refactor pass runs straight after the merge, before the next item starts, and
   lands by its own PR after QA runs again on what it touched.** The refactor developer
   commits on its own branch; whoever spawned it opens the PR. A pass that changes
   nothing says so and opens no PR. A QA fail on its change goes back to it once; a
   second fail drops the change, with a note on the plan, and the item still closes.
8. **What the refactor developer cannot settle goes to the plan,** as a claim for a new
   W-item, filed by whoever spawned it: a wrong approach, a change of scope, a doc that
   must change. It never reverts a merged item on its own.
9. **No phase exits and no release is proposed with a refactor pass outstanding.**
   `main` holds code that has been tested and not yet reviewed only between an item's
   merge and its refactor pass.
10. **Docs before code is checked at dispatch.** An item whose architectural addition has
    no merged doc is not dispatched. The refactor pass reports a `doc-conflict` where the
    code follows a live instruction and an ADR says otherwise
    ([FWADR-027](fwadr-027-living-architecture.md)); the ADR is then rewritten.
11. **Batch mode keeps its integrator.** It integrates the batch and runs the practical
    QA over it; the review it used to carry becomes one refactor pass over the batch
    after the merge ([FWADR-016](fwadr-016-batch-mode-integrator-qa.md)).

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
- **Unreviewed code reaches `main`.** The release gate and decision 9 keep it from
  production; nothing but the plan's status makes the refactor pass happen.
- **The Orchestrator deciding from evidence is still the session that wanted the item
  done.** The QA subagent is fresh; the decision is not.
- **English-only:** that the refactor developer declines more than it fixes, and that
  QA reads no code.
- **The Template Developer's wording, not the user's:** what the two markers now mean
  (5); QA again after the refactor pass, the pass before the next item, and a twice
  failed refactor change being dropped (7); no release with a pass outstanding (9); the
  check at dispatch (10); batch mode (11).
- **The scope check and the doc match now report after the merge.** A file changed
  outside an item's `touches`, or code that follows a forgotten instruction against an
  ADR, is on `main` when it is found.

## Consequences

- A feature reaches `main` after one build and one practical test. The retry loop is
  driven by whether the feature works, not by findings in the diff.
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
