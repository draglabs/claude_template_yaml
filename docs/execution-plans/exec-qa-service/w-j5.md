---
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The board", "Each tab is a board of six lanes"'
  - path: docs/execution-plans/exec-qa-service/design/board-six-lanes.md
    purpose: 'what the approved drawing shows, and the ruling on an open card'
  - path: docs/execution-plans/exec-qa-service/design/board-six-lanes.html
    purpose: 'the approved drawing (static, made-up data)'
---

# W-J5

## High level

**What:** Each tab draws its project's open tickets as cards in six lanes (Not started, Blocked, In progress, QA, In review, Acceptance), on the full page ("the details view"). The bubble's window on the dev site, and any window too narrow for lanes, keeps the stacked list of tickets waiting for him, as today. The spec's table and the paragraph under it are the rules.

**Acceptance criteria:**
- [ ] A ticket is in exactly one lane, by the spec's table: a label wins over a blocked-by link; whose a ticket is, is its assignee's name (`FW_Refactor_Developer`, `FW_Paperclip_Lead`, a builder is `FW_Parallel_Developer` or `FW_Orchestrator`); the status decides nothing but `blocked` with an open link. One function decides the lane and is tested as a table
- [ ] Under its name each lane says what fills it, labels by name. The head of the board counts what waits for him, by lane; `lead_review` and the Lead's unlabelled tickets are shown as accepted and not counted. A tab is shown for a project with any open ticket, with how many wait for him there
- [ ] Every card is drawn alike in every lane: identifier, title, how long it has been there, its holder where the spec says to name one, "not picked up" when no run has touched it, "stopped" plainly on a `blocked` ticket with no label and no link, and for a card waiting on a link the ticket it waits for, where that one stands, and that it starts by itself
- [ ] His buttons, by lane: Start (W-J1's press), Open to answer, Open to try, Accept, and Ask the team on a slow In progress card, which opens the card's notes box and sends as Notify the team does. Opening a waiting card gives what its section gives today (the rundown, notes, presses, pull requests, held and settled presses, "Finish this press" unchanged); no press, record or sentence changes. Ruled 2026-12-10: Ask the team, and Open to answer on a ticket outside Planning, are W-J12; until then those cards link to the ticket on the Paperclip board and say so ("Open on the board", "Answer on the board")
- [ ] A list that came back full is said on the page, with how many are shown; dropped rows are said as today
- [ ] With `self-refresh` on, cards arrive, leave and change lane in place under W-H7's rules (never under his typing, focus or an open card; the foot bar); with it off the board is drawn at each open
- [ ] Keyboard and a screen reader: lanes are named regions, cards are reachable in order, counts are text; no information by colour alone
- [ ] Below a stated width, and in the bubble's window (the framed overlay) at any width, the page is the stacked list of waiting tickets as today, the "Not started" stage included; the item states the width and why. Widening and narrowing a window moves between the two with no reload and loses no typed text, focus or open ticket. Ruled 2026-12-10: the tab counts are the board's in both layouts (a settling press is not counted, `fdr_blocked` is; a project with only team tickets has a tab counting 0 that says nothing waits for him), so a number never changes as a window is widened
- [ ] Behind `lanes`: off, the page is exactly as today. `start-press` on with `lanes` off still works
- [ ] Tests: the lane table; the page from W-J3's data with every kind of ticket; both switches in the four combinations; a real-browser pass at wide width

## Contingencies

- No narrow lane layout is built and no redraw of the overlay or phone is waited for (the user, 2026-12-10, spec `0a50644`): narrow is today's stacked list. The ticket view and Archive are not yet drawn to six lanes: keep today's Archive and ticket material.
- The drawing sets direction; where a real constraint makes it wrong, deviate and record one line (FWADR-039).
- Depends on W-J1 (Start) and W-J4 (the reads).
