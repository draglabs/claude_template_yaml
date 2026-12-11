---
flag: none
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The board", "A planning ticket and what it became link both ways"'
---

# W-J7

## High level

**What:** An identifier of the project's own board, anywhere in a ticket's text, is drawn as a link to that ticket in the view; so a closed planning ticket's closing comment links to what it was cut into, and a card cut from a planning ticket links back.

**Acceptance criteria:**
- [ ] In ticket text the view draws (description, comments, rundown, notes as shown), an identifier of the project's own board is a link: to its card when the ticket is open, to the Archive when it is closed and kept, otherwise to the ticket on the Paperclip board in a new tab (`rel="noopener noreferrer"`)
- [ ] An identifier of another board, a string that only looks like one, and an identifier inside code or an existing link are left as they are; nothing from the board becomes markup except through the existing Markdown path (W-H6), and the link's address is built by the service, never taken from the text
- [ ] A line `Cut from <identifier>` in a ticket's description gives its card a link back to the planning ticket; absent, no link and no error
- [ ] A closed planning ticket in the Planning tab's Archive shows the tickets its closing comment names as links; no form of that comment is depended on
- [ ] No extra board call per identifier: a link's target is decided from what the service already keeps
- [ ] With it, from W-J5's security pass (ruled 2026-12-10): an identifier outside a ticket name's shape (`wellformed.ticket_name`) is refused at the read and counted as unreadable, in every list: two identifiers that differ only in punctuation (`ACM-1.2`, `ACM-1-2`) share one section key (`view.key_of`), so one's card button could submit the other's form
- [ ] With it, small (ruled 2026-12-10): the tab labels and today's section titles isolate the board's text from the service's words around it (`<bdi>`), as the cards do; W-H7's "reload it to see the latest" sentence is shown once, not in the head and the foot bar both
- [ ] Tests: each target; the look-alikes; hostile text around an identifier; the fragment and the full page draw the same

## Contingencies

- Links apply to both views, the lanes and the stacked list.
- ⚠️: it draws board text as links; the refactor pass attacks it.
- `flag: none` (the user's ruling, spec `b217d11`): QA and the security pass on the branch before it merges. After W-J16. The bubble's window draws the stacked form by the same code, with no branch of its own.
