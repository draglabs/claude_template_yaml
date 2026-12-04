---
parallel-safe: false
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The board", "One tab per board project"'
---

# W-H3

## High level

**What:** The view's tickets are shown under tabs, one per board project, with the Planning project last. The user (2026-12-03): "have tabs along the top... so i can see the website tickets, the planning tickets etc. broken out by tab. that way they dont get mixed up."

**Acceptance criteria:**
- [ ] One tab per board project that has a ticket waiting, named as the board names the project, with its count; the Planning tab always shown and last, holding the planning tickets and the New Ticket box
- [ ] Every ticket is in exactly one tab; a pressed ticket that keeps its section keeps it in its tab; a ticket whose project name is not known is in a tab that says so, never dropped
- [ ] With no tab asked for, the view opens on the tab whose ticket has waited longest; with nothing waiting anywhere, on Planning
- [ ] The tab is in the address. A reload, a press answered in place, the redirect after a press without script, and the section re-read for a pending ticket all stay on the tab they came from. An unknown tab in the address opens the default and is not an error
- [ ] Tabs are links and work without script; with script, changing tab does not read the board again
- [ ] What was tested, the flags and the Release row are below the tabs on every tab
- [ ] Keyboard and screen reader: the tab row is a navigation landmark, the current tab is marked as current, and focus after a press is unchanged
- [ ] In the bubble's frame the tabs behave the same and never navigate the top window
- [ ] Project names from the board are escaped everywhere they are drawn, the address included

## Contingencies

- A board project that shares its name with Planning, or two projects with one name: tabs go by project id, names are only what is drawn.
