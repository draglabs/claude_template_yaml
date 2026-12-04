---
parallel-safe: false
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-view-build.md
    purpose: 'section 3''s notes and presses, section 6 (New Ticket and planning tickets), §"The comments on a ticket"'
  - path: docs/dev_framework/paperclip-planning-ticket.md
    purpose: 'what the two planning presses mean'
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The board": the press record, the refusal when a board is behind'
---

# W-B2

## High level

**What:** Drafts, Notify the team, QA complete, Accept, the New Ticket box and the planning tickets with their two presses, each recorded.

**Acceptance criteria:**
- [ ] A draft is under the signed-in person and reaches nobody until sent; Notify the team posts one comment starting `QA notes` and removes exactly the drafts it sent; a refused post keeps them
- [ ] QA complete posts its comment and in the same update clears `fdr_qa_1` and assigns the ticket, `in_progress`, to `FW_Refactor_Developer`
- [ ] Accept (with its "keep the flag" tick) posts its comment and in the same update swaps `fdr_qa_2` for `lead_review` and assigns the ticket, `in_progress`, to `FW_Paperclip_Lead`
- [ ] New Ticket creates one ticket in the board's Planning project for `FW_Strategist`, its description starting `New ticket`
- [ ] A planning ticket (Planning project, `fdr_question`, on `FW_Strategist`) shows only the Strategist's last comment; its one button is Write the ticket until a comment of the stakeholder starts so, then Cut the ticket; a press posts the comment and clears `fdr_question`, `in_progress`, no reassignment
- [ ] Every comment the service posts ends with who pressed and the deployed commit
- [ ] Only a username in `pressers` may press or send; anyone else sees no buttons and a forged post is refused
- [ ] One press per ticket per round, recorded with what the board answered; a second is refused with one sentence
- [ ] A label or agent missing on the board refuses the press whole: one sentence, nothing posted
- [ ] A press changes its own section and shows its result there; the page neither navigates nor scrolls
- [ ] A press, a notes comment and a new ticket still work when the deployed commit is not known: the closing line says who pressed and `deployed commit not known` in place of the commit; nothing is refused for that reason alone

## Contingencies

The board refuses `blocked` without an `unblockDescriptor` and wakes the old holder when a comment is posted before the reassignment: the update goes first, or both in one call. Setting labels is by id; the ids are read from the board, never configured.
