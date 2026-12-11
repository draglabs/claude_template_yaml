---
flag: none
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"After a press"'
---

# W-J9

## High level

**What:** While a press's request is on its way to the service the page shows nothing: the button and the text are unchanged for as long as the service takes (seen for 40 s in W-J3's QA, with the request held at the front). A double click sends one request, so nothing is harmed, but he cannot tell his press was taken. Say so, in both views.

**Acceptance criteria:**
- [ ] From the press until the service answers, the pressed button is disabled and says it is being sent, and the section says so to a screen reader once, politely. Every press: Start, QA complete, Accept, Run it again, Notify the team, Send to team, and a note's Save where it posts
- [ ] When the service answers, the section goes to the normal answered or held state, exactly as today
- [ ] When the request itself fails (no answer, the connection lost, a status that is no answer of the service's), the button comes back enabled with a sentence saying the press may not have been sent and what to do; his typed notes are still in the box. Nothing is retried by itself
- [ ] Nothing changes in what is posted or recorded; one press is still one request; with script off the page is as today
- [ ] Both views: the stacked list (also in the bubble's window) and, once built, the lanes' cards use the same behaviour
- [ ] With `self-refresh` on, a section whose press is on its way is not re-drawn under it (W-H7's rule already says "a press in flight"); the foot bar and the sending state do not contradict each other
- [ ] Notify the team and Send to team check that there is something to send BEFORE the read that confirms the ticket: with nothing to send, no board call is made and the same sentence is said (W-J8's security review: one ticket read a post, with nothing to send)
- [ ] A settle made by the service's own read (the timer, a list read that settles a held or given-back press) marks a change like any other, so the next ask is not answered from lists older than the settle
- [ ] The settings page says, by the feature switches, that the view follows a switch within ten seconds (a switch turned off and on again within the floor shows one floor later; Template Developer, 2026-12-10)
- [ ] Tests: each press; the failed request; a slow answer (the try harness's `front` hold, 40 s) in a real browser

## Contingencies

- `flag: none`: a small fix to live behaviour, script only. If it turns out to need a change in what the service answers, stop and say so.
- After W-J1's fix-forward and W-J2, so it conflicts least; it does not wait for the lanes.
