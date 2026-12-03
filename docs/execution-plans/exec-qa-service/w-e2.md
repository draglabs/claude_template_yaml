---
parallel-safe: true
touches:
  - .github/workflows/qa-service.yml
---

# W-E2

## High level

**What:** A GitHub workflow that runs the service's tests on every PR that touches `qa_service/`.

**Acceptance criteria:**
- [ ] Runs `python3 -m unittest discover -s qa_service/tests` on the Python version the README names
- [ ] Triggers only on changes under `qa_service/` or the workflow itself
- [ ] Uses no secret

## Contingencies

(none)
