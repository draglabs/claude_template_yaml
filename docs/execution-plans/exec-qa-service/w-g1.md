---
parallel-safe: false
touches:
  - qa_service/tests/
---

# W-G1

## High level

**What:** Proof that a second project needs no code: a test suite that registers two projects with different boards, repos and release targets and runs every flow on both, side by side.

**Acceptance criteria:**
- [ ] Two registrations, one with two repos and three release tabs, served by one process in the tests
- [ ] Every press, note, harness post and approval on one is invisible to the other
- [ ] `grep` finds no project's name, domain or ticket prefix under `qa_service/` outside `examples/` and the tests' fixtures

## Contingencies

(none)
