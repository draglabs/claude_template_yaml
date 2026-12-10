---
flag: none
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The board" (what an open page costs the board)'
---

# W-J8

## High level

**What:** A signed-in user can make the service read the board as often as he asks. W-H7's security review measured it: 100 requests for one section caused 194 board calls, and each open of the view starts a read; nothing limits either. The service's own timer is bounded (one read a period while a page asks); the reads a request can cause are not. Give each project a floor per kind of read, so requests inside the floor are answered from what the service last read, with its age, as the open page already is.

**Acceptance criteria:**
- [ ] The service keeps, per project and per kind of read (the lists; one ticket's reads), when it last read. A request that would cause a read inside the floor is answered from what is kept, and the page says how old that is in the words it already uses for a kept list
- [ ] The floors are declared in one place with the other periods and stated in the README with what a user can now cost the board per hour at most. Proposed: the lists 15 s; one ticket 5 s; neither longer than the shortest interval of the pressed-section watch, so the watch, which counts as one reader, keeps its timing and settles a held press when it does today
- [ ] A press is exempt: it always reads the ticket and writes at once, and the read it makes counts for the floor of those after it
- [ ] The floor is per project, not per person or session: many users, tabs or sessions together cost what one does. A signed-out or other-project request causes no read, as today
- [ ] Nothing a person waits for is lost: the first open after a press, a note sent, a switch changed or a settle is not answered from a list older than that event
- [ ] The service's own timer (W-H7) and the Archive's reads are not slowed, and their reads count for the floor
- [ ] Tests: the measurement that found it (many section requests, many opens: board calls bounded by the floor); the watch still settles a held press on time; a press inside the floor; two projects do not share a floor; the kept answer says its age

## Contingencies

- `flag: none`, a security fix to live behaviour. If a way is found in which a floor can break or delay a press, stop and say so: it then ships behind a switch.
- ⚠️: found by W-H7's security review; it predates W-H7 (the pressed-section watch).
- With `--short-periods` in the try harness the floors shorten with the other periods.
