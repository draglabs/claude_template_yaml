---
parallel-safe: false
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The board", "After a press"'
---

# W-H4

## High level

**What:** On 2026-12-03 the user's Accept reached a board that took 13 seconds to apply it. The update was cut at the 5-second per-call timeout, the press was held as unconfirmed, nothing settled it until the next full open of the view, and the page read to him as a failure: "The first accept did not seem to work, then i clicked it again and it worked." Eight seconds slower and the button would have come back with the first press still landing.

**Acceptance criteria:**
- [ ] A press's update is given what is left of the press's time as its timeout; the press's time is 30 seconds; reads keep their own shorter timeout
- [ ] A held press settles with nothing done by the person: its section is asked for again on a timer, and that asks the board for that one ticket. It never sends the update again
- [ ] Landed means the label gone or the press's own comment on the ticket (its fixed first line, its "By" line and its commit line, by a board user). Either settles the row as done
- [ ] The button comes back only when a read begun two minutes or more after the service stopped waiting for the update finds neither sign. The count is from the give-up, never from the start of the request
- [ ] The held row keeps what is known: the board's status, or "no answer after N s" and which call. The log line for a press that is not done carries the same. No body, no token
- [ ] The held sentence says not to press again and that the page settles itself; when it settles, the section shows the press's ordinary result
- [ ] Tests: a board that applies the update after 13, 25 and 60 seconds each end as one comment and one hand-over; a board that never applies it gives the button back after the two minutes and not before

## Contingencies

- If the board's comment list cannot tell the press's comment from an older one of the same kind on the same ticket (round one then round two), use the commit line and the time; say in the README what is compared.
