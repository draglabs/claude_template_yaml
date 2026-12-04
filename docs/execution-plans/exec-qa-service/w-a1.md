---
parallel-safe: false
touches:
  - qa_service/README.md
references:
  - path: docs/dev_framework/qa-service.md
    purpose: 'the specification, §"How it is built"'
  - path: slot_supervisor/README.md
    purpose: 'the layout to follow: decisions apart from side effects, a fake per interface'
---

# W-A1

## High level

**What:** Read ThankMu's QA view against the specification and decide, file by file, what is ported, what is rewritten and what is dropped; then write the service's layout and its two pinned dependencies into `qa_service/README.md`.

The Orchestrator runs this itself. ThankMu's code is read-only and read from its `origin/main`, never its working tree: `git -C <the checkout the Template Developer names> archive origin/main src/thankmu/qa tests | tar -x -C <a scratch directory outside this repo>`. The user opted in to reading it; read nothing else in that tree.

**Acceptance criteria:**
- [ ] A table in the README: each ThankMu module (`board.py`, `waiting.py`, `reading.py`, `sending.py`, `store.py`, `grammar.py`, `signin.py`, `cache.py`, `history.py`, `repos.py`, `release.py`, `manager.py`, the views and templates), marked ported, rewritten or dropped, with one reason
- [ ] The module layout of `qa_service/`, naming the interface and the fake for the board, the git host, an app's endpoints and a webhook
- [ ] The template engine and the server chosen, each pinned, each with one reason
- [ ] No code of ThankMu's copied into the repo by this item

## Contingencies

Known wrong in ThankMu's view and not to be carried over: three waves of board reads on open (12 s cold); project names cached per process; requests signed with a person's operator key; tickets listed company-wide with no scoping per project; Accept handing to the refactor developer; the notes comment not starting `QA notes`; no New Ticket section; `checklist.py` and `gitlab.py` commit comments (the old first version). Its three tables (Note, Press, Approval) are Postgres; the service's are SQLite, one file per project.
