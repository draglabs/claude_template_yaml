---
parallel-safe: true
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-view-build.md
    purpose: '§"The bubble", §"The overlay"'
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The bubble"'
---

# W-C1

## High level

**What:** `bubble.js`, served by the service: the bubble and its overlay, as a thin client a project includes with one line.

**Acceptance criteria:**
- [ ] The guide's bubble, in the place and at the size `qa-view-build.md` §"The bubble" gives (upper left), keyboard reachable, a second button for the Release Manager once W-F1 lands
- [ ] It draws nothing on a page whose origin is not in the project's `dev_origins`
- [ ] Same registrable domain: the view opens as an overlay in a frame; otherwise as a page
- [ ] The three messages of the specification, each checked against the other side's origin; Escape, the dimmed area and the bubble close it; focus returns to the bubble
- [ ] The service's responses allow framing by `dev_origins` only
- [ ] The window is signed in by the service's own session; not signed in, it shows the sign-in; the script holds no key or token
- [ ] The window lists the project's `links` (label and address) under the service's own entries; a slot opens the project's own page in the top window and is neither framed nor fetched by the service; an address outside the project's `dev_origins` is refused at registration
- [ ] The script is small and has no dependency. `/bubble.js` is answered per host: a generated preamble that carries only that project's own `dev_origins`, then one static body that is the same for every project, carries no project's name or address, and reads its own `src` to find the service. There is no second request, so a project's policy needs only `script-src` and `frame-src`

## Contingencies

(none)
