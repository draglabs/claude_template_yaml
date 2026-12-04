---
parallel-safe: true
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"Harness runs"'
---

# W-D1

## High level

**What:** Harness results come in, are kept, and can be read by commit, suite and case; "Run it again" calls the project's webhook.

**Acceptance criteria:**
- [ ] `POST /api/harness` accepts the fixed format with the project's token and refuses anything else with a reason; a token of one project is refused on another's host
- [ ] Every run is kept; the view's "What was tested" shows the latest run for the deployed commit, by plain-language title, with a skip's reason
- [ ] The harness page lists runs and filters by commit, suite and case
- [ ] Run it again calls `harness_webhook`, signed; absent when none is registered; a failed call is said in one sentence
- [ ] A result for a commit that is not deployed is kept and not shown as the current one

## Contingencies

(none)
