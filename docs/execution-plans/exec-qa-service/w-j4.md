---
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The board" ("The open tickets are read in one list for the company")'
---

# W-J4

## High level

**What:** The lanes need a project's open tickets that carry no waiting label, which the service does not read today. Read them, keep them, and say what it costs the board. No page change in this item.

**Acceptance criteria:**
- [ ] With `lanes` on for a project, a refresh reads the company's open tickets in one list call and keeps, per ticket: project, status, assignee (and the assignee's name, from the agents already read), labels, the open-blocker count and the blocker's identifier, goal, whether a run is active and when a run last touched it, title, and how long it has been in its lane
- [ ] The item says, with numbers from the harness and the arithmetic for the live board (29 rows, about 5 KB a row, read on 2026-12-10), whether the one list can replace the per-label lists instead of adding to them, and builds the cheaper one if nothing is lost (the waiting tickets' own reads, stays and rundowns are as today). The README states what an open page costs the board per hour with `lanes` on and off
- [ ] The goals are read once a refresh (`GET /companies/<id>/goals`); a board that has none, or refuses, is no error
- [ ] A list that comes back full is kept as such, with how many came; a malformed row is dropped and counted as W-H12 does; text is made well-formed where it enters (W-H14)
- [ ] Kept through a restart like the kept list; the kept list's version changes when a lane's content would
- [ ] Switch off: no new call to the board and nothing new in the store's behaviour
- [ ] Nothing of another project or company is kept or shown: the list is the company's, the store is the project's
- [ ] Tests: the reads against the stand-in (W-J3's data); cost counted per refresh; the full list; the board slow, dead and refusing for the new calls without harming today's reads

## Contingencies

- If the lanes cannot be drawn without one read per unlabelled ticket, stop and report to the Template Developer: that cost is not accepted.
- Slow is "In progress six hours with no run"; unknown run history is not slow. Keep what is needed to say it, not a history.
- ⚠️: it changes what the service asks of the board on its timer.
