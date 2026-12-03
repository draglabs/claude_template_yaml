---
parallel-safe: false
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-view-build.md
    purpose: section 3
---

# W-B3

## High level

**What:** A pressed ticket keeps its section and says where it is; each ticket shows its board project's name and a one-paragraph summary; sections start collapsed with the notes box and buttons outside the fold.

**Held until the user confirms these in the Template Developer's session.** The Template Developer then writes them into `qa-view-build.md` and releases this item.

**Acceptance criteria (draft):**
- [ ] After a press the section stays until the next check is ready, showing one of: queued with how many runs are ahead; running, for how many minutes; nobody on it, in plain words, when no run exists for more than a few minutes
- [ ] The states come from one read of the board's runs, shown late and never holding the page
- [ ] Number, board project and title on each ticket; under it the `**What:**` paragraph of the planned item
- [ ] A section starts collapsed; only the builder's long comment is inside the fold; the notes box and the buttons are always visible

## Contingencies

(none)
