---
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The board", "Start is a press"'
---

# W-J1

## High level

**What:** A new ticket is not built until the founder presses Start. A ticket carrying `fdr_start` is shown on today's page with a Start button; the press clears the label and starts the ticket. This item gates a framework change: agents cut tickets with `fdr_start` only after it is installed.

**Acceptance criteria:**
- [ ] A ticket carrying `fdr_start` is drawn in a stage "Not started" in its project's tab, before the QA stage, and counted in the tab's number
- [ ] Its section has a Start button and an optional notes box. The press posts a comment whose first line is `Start`, then his notes as the other presses carry them; clears `fdr_start`; and sets `in_progress` when the ticket has no open blocker. With an open blocker it clears the label and does not write the status. The ticket's status before the press decides nothing
- [ ] Before it writes, the press reads the single ticket again and decides by that read (`blockedBy`: an open blocker is one the board has not resolved); on the page, the list row's `blockerAttention.unresolvedBlockerCount` says whether a blocker is open and names it, and the section says the ticket will begin by itself when that one closes
- [ ] Start is recorded, pre-checked against the board and held like the other presses: W-H4's settle, W-H15's landed rule (the label gone counts as landed only with the press's own `Start` comment on the ticket; otherwise after two minutes it did not reach, notes back as drafts), W-H10's stay token, one press from two tabs
- [ ] The board has no `fdr_start` label: no such tickets, no error, nothing drawn, and the label is asked for again as the wanted labels are
- [ ] A viewer sees the stage and no button; the post passes the same gate as every press
- [ ] Behind the soft switch `start-press`, off by default: with it off the page, the reads of the board and the store are exactly as today
- [ ] The try harness has a ticket carrying `fdr_start` with and without an open blocker, and the stand-in board answers the press as the real one does (two writes, the update then the comment). README: the press and its switch
- [ ] Tests: both press outcomes (blocker open, none); the blocker closing between the page and the press; the label missing on the board; held, landed late, never landed with notes; switch off unchanged

## Contingencies

- The stacked page stays for good as the narrow view and the bubble's window (the lanes are the full page only), so the "Not started" stage is built to last there, not as a stopgap.
- Outcome sentences on the press record: add none that later code keys on; W-J2 replaces the stored endings with a code column right after this item.
- Board facts, read on the live board at v2026.1207.0: the list row carries `blockerAttention` (`unresolvedBlockerCount`, `sampleBlockerIdentifier`, `directBlockerIssueId`); `blockedBy` and `blocks` are only on the single ticket read. An `fdr_start` ticket is `blocked` and assigned to its builder before the press.
