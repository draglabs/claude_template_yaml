---
parallel-safe: false
flag: none
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The settings page", "Feature switches"'
  - path: docs/dev_framework/coding-standards.md
    purpose: '§"Feature flags": the soft-switch form and the rules both forms share'
  - path: docs/dev_framework/adrs/fwadr-049-local-cycle-qa-then-refactor.md
    purpose: 'decision 4a'
---

# W-H8

## High level

**What:** The QA service has no dev instance, so its features ship behind soft switches: per project, off until switched on from the settings page, changed with no deploy and no restart. The user (2026-12-03): "if the app does not have a dev instance like the qa application we are working on then it can just ship the feature flag in as a soft switch. It loads it up, switches it on, and works it. Only reason is that if switching it on breaks the program it can switch it back off." This item is the mechanism; it has no switch of its own (`flag: none`), and the items after it build behind it.

**Acceptance criteria:**
- [ ] One list in the code declares every switch: its name, a sentence a person reads on the settings page, the W-item that added it and the date. Asking for a name that is not on the list is an error at once, in a test and at run time, never "off"
- [ ] A switch is per project, stored in the project's store, off by default, and read at each request: switching it changes what the next request does, with no restart. One project's switches never affect another's
- [ ] The settings page lists the switches with their sentences and state; a presser switches one on or off through the page's existing gate; each change is recorded (who, when, which switch, to what) like the page's other changes. With no switch declared the section says so in one line
- [ ] One call answers "is this on for this project" and every feature uses it; a test helper runs a test with a switch on and with it off
- [ ] A switch still stored for a name no longer on the list is ignored and cleaned up at open, and said once in the log
- [ ] The README says how to add a switch, how to build behind one, and that a switch is removed from the list, with its branches and its off-state tests, once its feature is accepted

## Contingencies

- The list starts empty. The first features built behind it are the board chat (W-H5) and the self-refreshing view (W-H7).
