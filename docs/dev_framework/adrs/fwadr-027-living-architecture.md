# FWADR-027: Living architecture — a code review must not reverse the user

**Status:** accepted
**Date:** 2026-07-31
**Owner:** Template Developer

## Context

The user reported (2026-07-31) a loop that silently reverses their own orders:

1. The user gives an instruction that conflicts with an accepted ADR.
2. The builder builds it.
3. A fresh subagent that reads the code against the docs sees the divergence
   and faults it.
4. The fault is "fixed": the code is changed back to match the ADR.

The user's instruction is gone, and **nothing announces that it was
overridden**. Their framing: *"the reviewer may be actually the executor of
many conflicts."* That is precisely right — whoever reviews the code does not
decide anything, but it is the component through which a stale document
overrules a live human.

Three framework properties combine to produce it, none of them a model defect:

1. **The code review is structurally blind to the conversation.** The
   Refactor Developer is a fresh subagent reading the diff, the W-item file,
   the canonical docs and `coding-standards.md`. It has no access to the
   session where the instruction was given. A user-ordered deviation and a
   careless one are *the same observation* from inside that brief. It cannot
   distinguish them, so without a channel it applies the only rule it has.
   The Integrator-QA ([FWADR-016](fwadr-016-batch-mode-integrator-qa.md)),
   which writes fix commits on a batch, is blind in the same way.

2. **A brief that treats every divergence alike closes the escape hatch.** An
   instruction such as *"call out any divergence, **even if it looks
   reasonable**"* removes the one judgment a thoughtful reader might have
   used.

3. **Without a path that means "the document is what's wrong", every
   divergence routes to the code.** Fixing it re-codes the user's order away;
   noting it as a known limitation mischaracterizes it as a limitation in the
   *code*, when the limitation is in the *doc*. Neither updates the ADR.

Root doctrine: CLAUDE.md §"Two process rules" rule 1, docs before code, is
written for *undocumented additions*. Read as "the code must match every
accepted doc", it silently does duty for *contradicted existing decisions*
too, and appoints whoever checks code against docs as the enforcer of a stale
file.

This is the same failure class as [FWADR-025](fwadr-025-named-deliverables.md)
(stale doctrine outranking a live instruction) and
[FWADR-026](fwadr-026-curator-role.md) (a churned doc arguing its old
position over the user's latest ruling) — but in the code review, where it is
worst, because the review acts on the code and the reversal is never
surfaced.

## Decision

**An ADR is the best current record of a decision, not a constraint that
outranks the user. When the two conflict, the ADR changes.**

1. **Record the deviation on the W-item — the load-bearing mechanism.** A
   `## User-directed deviation` section (naming the ADR, quoting the
   instruction, dated) is added **when the instruction is given**, not after
   the refactor pass trips on it. Format in
   [`../../execution-plans/README.md`](../../execution-plans/README.md)
   §"User-directed deviations". Nothing else in this ADR works without it: the
   refactor pass is blind by construction, so this section is the *only* channel
   through which intent reaches it. It records that a conflict is intentional;
   it does not settle it.

2. **Finding class `doc-conflict`, reported by the refactor pass.** The
   Refactor Developer ([`refactor-developer-brief.md`](../templates/refactor-developer-brief.md))
   looks for the section before it calls a divergence from an ADR a fault.
   Present and matching → `doc-conflict`: it names the ADR, the section and
   what it now contradicts, and does not change the code. Absent → an ordinary
   finding (an accepted ADR is violated). Present but narrower than the actual
   deviation → the part beyond it is an ordinary finding, named exactly. A
   `doc-conflict` blocks nothing: the item is already merged, and what follows
   is the ADR's rewrite. Integrator-QA must not write a fix commit reverting
   such code, nor file an integration claim against it.

3. **Reconcile, never re-code.** A `doc-conflict` in the refactor pass's
   return routes to the ADR, not to the code. In Developer mode the Developer
   rewrites the ADR or asks (below). In Orchestrator mode it goes on the
   plan's Notes and to the user, and the ADR is then rewritten.

4. **The Developer holds targeted ADR-rewrite authority.** On a `doc-conflict`:
   **rewrite the ADR** when the user's intent is clear — an explicit
   instruction this session, or their **last position** on the topic per
   [FWADR-026](fwadr-026-curator-role.md) §"Reading a churned document" settles it.
   **Ask the user** when intent must be reconstructed rather than transcribed.
   The threshold is the existing 80/20 ladder, not a new test. The asymmetry is
   what makes this safe: **asking costs one exchange; silently reverting the
   user's order costs a build, and they may never find out.** When uncertain,
   ask — never default toward the old ADR merely because it is written down.

5. **Rewrite, never append.** A `Revision` section stacked on a contradicted
   ADR leaves the superseded decision arguing its case at the top of the file,
   where every future agent reads it first. Rewrite the body to state the
   decision that now holds; git keeps the history. Doctrine and enforcement
   in [FWADR-036](fwadr-036-prose-as-code.md) — cited here, not restated.

6. **Rule 1 qualified at the root.** CLAUDE.md and `dev_framework.md` §"Two
   process rules" scope docs-before-code to *additions*, and state that a
   conflict between a live instruction and an existing ADR resolves
   doc-follows-instruction. An undocumented addition is refused at dispatch:
   an item whose architectural addition has no merged doc is not dispatched
   ([FWADR-049](fwadr-049-local-cycle-qa-then-refactor.md)). The
   distinction is between code with no decision behind it and code with a
   *newer* decision behind it than the file has.

**Boundaries on the authority.** It covers ADRs the instruction actually
contradicts, not neighbouring ones the Developer disagrees with. It *records* a
decision the user made and never makes one — if the Developer finds itself
deciding architecture rather than transcribing a ruling, that is path 2. The
ADR rewrite lands in the refactor pass's PR, or by a PR of its own when the
pass changed no code, before the item goes to `done`; the plan's Notes name
which ADR was rewritten under which instruction.

## Consequences

**Buys:** the user's instruction stops being silently reversible by a
subagent that cannot see them. The ADR corpus tracks reality instead of
drifting into a body of rules the project works around — the "living
architecture, not doctrine" property the user asked for.

**Costs:** one more W-item section to write, and it must be written at
instruction time. If the builder forgets, the refactor pass sees an ADR
violation and may change the code back to the ADR — the very reversal this
ADR exists to stop. The pass's return lists what it changed, so the reversal
is at least announced; the recovery is a round trip.

**Makes harder:** genuinely accidental ADR divergences are now one W-item
section away from being waved through. The `doc-conflict` path is only as
honest as the deviation record; a builder that writes the section to keep a
careless divergence has defeated it. Mitigation is that the section is user-visible, quotes a
specific instruction, and lands in the merge commit.

**Mechanism honesty.** The deviation record is a doc convention, not a check —
no script can verify that a quoted instruction was really given. What *is*
mechanical is the routing: the refactor brief branches on the section's
presence, so the pass does not fault a recorded deviation by accident. Named as an
English-only rule under
[Template Developer doctrine](../template-developer.md)
§"Framework-change doctrine".

**Open question deliberately not decided.** `README.md` §"What goes here" names
**Non-negotiables** — security boundaries, compliance constraints, scaling
assumptions. A marker forcing those to always take the ask-path rather than
auto-rewrite would be a cheap safety valve. It is *not* shipped here, because
inventing a category of ADR that outranks the user is the exact doctrine
attractor this ADR removes, and that call is the user's to make rather than the
framework's to assume. Raised for a decision, not deferred silently.

## Alternatives considered

- **Give the Refactor Developer access to the conversation.** Would fix the
  blindness at its source, but destroys the fresh-eyes property that makes the
  code review worth having — a reader that has read the session inherits its
  rationales and stops being independent. Rejected.

- **Let the builder wave a canonical-alignment finding through on judgment
  alone.** Simpler, and no W-item section required. Rejected: it makes every
  such finding negotiable by the party being reviewed, and removes the audit
  trail that makes the deviation reviewable afterwards.

- **Route ADR conflicts to the Strategist.** Correct on paper — the Strategist
  owns architecture. Rejected as the primary path because it is slow at exactly
  the wrong moment: the user is present, the instruction is fresh, and a
  handoff to another session to transcribe a ruling the user already gave is
  ceremony. The Strategist still owns *reversing* decisions; the Developer only
  records them.

- **Append a `Revision` section instead of rewriting.** Rejected — see
  Decision 5.
