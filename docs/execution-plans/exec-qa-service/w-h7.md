---
parallel-safe: false
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The board", "The open view keeps itself current"'
---

# W-H7

## High level

**What:** The view refreshes by itself. Today it opens from the kept list, reads the board behind that, and shows the result only at the next open. The user (2026-12-03): "I see the view does not refresh automatically, nor does it have an auto refreshing timer... i think i would prefer it refresh automatically."

**Acceptance criteria:**
- [ ] While a view page is visible, it asks the service on a timer (a stated period, about 20 seconds) for the kept list's version; the answer is small, comes from the store, and makes no board call in the request
- [ ] The service reads the board on its own timer (a stated period, about a minute) only while some page of that project has asked within the last few periods; with no page asking, no read is made. One read serves every open page of the project
- [ ] When the version changed, the page fetches and draws what changed in place, with no full reload: tickets arriving and leaving, a stage change, tab counts and which tabs exist, where a pressed ticket is, a held press settling
- [ ] A section is never re-drawn while its notes box holds unsent text or focus, while a press or a note in it is in flight, or while an opener in it is open and being read; it is marked "newer state available" and re-drawn when he leaves it or asks
- [ ] A ticket that left while he was typing in it keeps its section, with a sentence saying it is no longer waiting and what he typed is still there
- [ ] A hidden tab or a closed overlay stops asking; coming back asks at once. The timer backs off when the service or the board does not answer, and the page says when it last heard from the board
- [ ] Focus, scroll position and the current tab do not move on a refresh; a screen reader is told of a change once, politely, not on every tick
- [ ] The poll is a signed-in GET on the session; signed out, the page says so once and stops asking
- [ ] Tests: the whole flow against the fake board (a ticket finishes and returns while the page is open and the page shows it with no reload); the typing guard; no board read with no page open; two pages open cost one read

## Contingencies

- Built behind a feature switch (W-H8), off by default: with it off the view is exactly as it was. QA runs main, switches it on and works it.

- Whether the board's own data can say "nothing changed" cheaply is not known; do not depend on it. The cost that matters is the service's reads of the board: say in the README what an open page costs per hour.
- No push connection (server-sent events, WebSocket) in this item: the server keeps a thread per open connection.
