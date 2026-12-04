---
parallel-safe: false
flag: none
touches:
  - slot_supervisor/
references:
  - path: slot_supervisor/README.md
    purpose: '"How it is built" and "Not yet proven": a request holds the lock while a slot starts'
---

# W-A3

## High level

**What:** A request holds the server's one lock while its slot starts (`up --wait`, the seed), so a slow image pull or a slow health check in one project makes every other project's request wait, up to the command timeout. With ten slots across several projects that is no longer rare. The lock should cover only what must be decided one at a time: which slot number and which ports.

**Acceptance criteria:**
- [ ] The slot number and ports are reserved under the lock and the lock is released before the start; a second request, for any project, is answered while the first slot is still starting
- [ ] A reservation is visible to every later call exactly as a running slot is (cap, server limit, ports, the same ticket asking twice), and the supervisor still keeps no record of its own that a restart would lose
- [ ] A start that fails or is killed half way frees its number and ports; the reaper clears a reservation whose start never finished
- [ ] Release, reset and a template upload during a start of the same slot or project are refused or wait, and the README says which
- [ ] A test starts two slots of two projects with the first one's start blocked and shows the second answered

## Contingencies

- If "no record of its own" cannot hold with a reservation, stop and tell the Template Developer what record it would take and where.
