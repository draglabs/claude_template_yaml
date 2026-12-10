---
flag: none
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The board" (the six lanes, phase, links)'
---

# W-J3

## High level

**What:** The try harness serves QA of the rebuild. Its stand-in board knows only labelled tickets; the lanes need the tickets the live boards are full of. Also the three gaps W-H7's QA named.

**Acceptance criteria:**
- [ ] The stand-in board serves the company list of open tickets (`issues?status=todo,in_progress,blocked,backlog,in_review&limit=…`) with rows shaped as the live board's: `assigneeAgentId`, `status`, `goalId`, `labels`/`labelIds`, `projectId`, `blockerAttention`, `activeRun`, the description and `descriptionTruncated`; the per-label lists stay
- [ ] Try data in both projects: unlabelled tickets held by `FW_Parallel_Developer`, `FW_Orchestrator`, `FW_Refactor_Developer`, `FW_Paperclip_Lead`, another agent, and nobody; in `todo`, `backlog`, `in_progress`, `in_review` and `blocked`; an unlabelled `blocked` ticket with no link and an unlabelled `in_review` one; a ticket blocked by an open ticket and one by a closed ticket; a ticket with and without a run; one in progress more than six hours with no run
- [ ] Goals: `GET /companies/<id>/goals` on the stand-in, two goals, tickets with and without `goalId`
- [ ] Links: a closed planning ticket whose closing comment names tickets of its own board, a ticket whose description has a line `Cut from <identifier>`, an identifier of another board, and an identifier that is no ticket
- [ ] Control actions to set a ticket's assignee, status, blocker, goal and run, to close a blocker, and to make the open list come back full at a limit
- [ ] The three gaps: the press POST can be delayed past 30 s; `ticket … "round":"none"` takes the labels off (or the README names `closed` as the way a ticket leaves, and `none` is refused in words); the README says what a hidden tab and a screen reader are in the harness
- [ ] With none of the new data asked for, the service on main runs against the harness exactly as before (every existing recipe in the README still works); README: the new data and actions

## Contingencies

- `flag: none`: the harness is not the product.
- Shape the rows from the facts in this file and the spec, not from a guess at the board; no live board is read by this item, and no real name, address or key goes in the data.
- W-J1 adds its own `fdr_start` tickets; whichever lands second merges the other.
