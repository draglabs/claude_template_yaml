---
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The board", "A card names its phase"'
---

# W-J6

## High level

**What:** A card shows its phase, which is the ticket's Paperclip goal (its title is the planning folder's name), and the board can be narrowed to one phase.

**Acceptance criteria:**
- [ ] Each card shows its goal's title; a ticket with no goal, or whose goal the board no longer lists, shows no phase
- [ ] The board can be narrowed to one phase and widened again; the filter is the goal's id in the address, so a narrowed board can be linked and reloaded; lane counts and the head's counts follow the filter and say that they are narrowed
- [ ] An id in the address that is no goal of this project's company shows the whole board with a sentence saying so, not an error; the id is never drawn unescaped
- [ ] A project with no goals shows no phase control
- [ ] With `self-refresh` on the filter holds across refreshes and the poll
- [ ] Tests: with and without goals; the filter in the address; a forged id

## Contingencies

- No board has a goal yet: "no phase" is the common case at first, and must look finished.
- Behind `lanes`. Phase applies to both views: a section of the stacked list names its phase too, and the filter narrows it.
