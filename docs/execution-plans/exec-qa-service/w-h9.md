---
parallel-safe: false
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: 'the paragraph "A closed ticket''s rundown is read here", and "After a press"'
  - path: docs/dev_framework/paperclip-mode.md
    purpose: 'what fdr_review_pending means, who sets it and who clears it, and what a comment on a closed ticket does'
---

# W-H9

## High level

**What:** A ticket the Lead has closed with its rundown carries `fdr_review_pending` until the founder has read it, and the view gives him no way to see or clear it. The user (2026-12-04): "MOS-62 has been stuck on the board after i clicked the second accept". Each tab gets a last section, "Rundowns to read", with one press that removes the label.

**Acceptance criteria:**
- [ ] Behind a feature switch `rundowns`, off as shipped: off, the view, its board calls and its routes are exactly as before
- [ ] On: each tab ends with "Rundowns to read", listing that board project's closed tickets that carry `fdr_review_pending`, newest closed first, each with its identifier linked to the board, its title, the Lead's rundown (the ticket's last comment written by an agent) drawn through the existing Markdown drawing, and its pull-request links as other sections have them. With none, the section is not drawn. The tab's count includes them
- [ ] The tickets are found with one board list call per refresh for the project, not one per ticket; a rundown's text is read once per ticket and kept until the ticket leaves the list
- [ ] "Rundown read" passes the same gate and presser check as every press and sends one update that removes `fdr_review_pending` and nothing else: no comment, no status, no assignee. A test asserts the update's body holds only the label change. It is recorded as a press of its own kind with who and when
- [ ] A slow or failing board is handled by the existing rules for a press: held, settled by a read (the label gone means it landed), never sent twice, the button back only as those rules say
- [ ] A ticket that lost the label or was reopened by someone else before the press is refused whole with one sentence, and leaves the section at the next read
- [ ] A note sent from this section is a comment on the closed ticket; beside the box the section says that a note reopens the ticket for the Lead. The service does not touch the label when a note is sent
- [ ] The self-refreshing view (W-H7) covers the new section: a ticket that arrives or leaves is drawn without a reload
- [ ] README: the section, the press, the one extra board call a refresh, and how to try it

## Contingencies

- The board's list call may not filter by label and closed status together; then filter the label on the service's side from one call for closed tickets, bounded (the newest 100), and say the bound in the README.
- If the board refuses a label change on a closed ticket, stop and report it: do not reopen the ticket to clear it.
