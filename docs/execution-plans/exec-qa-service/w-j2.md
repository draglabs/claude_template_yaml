---
flag: none
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"After a press"'
---

# W-J2

## High level

**What:** Behaviour keys on four stored sentence endings on the press record (two from W-H15, two from W-H16), and W-J1 adds a press. A sentence is for a person; code should key on a code. Give the press record a column that names how the press ended, and keep the sentence for the page. No behaviour changes.

**Acceptance criteria:**
- [ ] The press record carries a code for how the press ended, from one declared list (for example landed, landed without its comment, did not reach, taken back, refused, superseded); every place that today compares or searches a stored sentence reads the code
- [ ] An existing store is carried over once, by the sentences it holds; a row whose sentence matches none keeps a code that says unknown and behaves as it does today; no settled press is re-judged
- [ ] What the page says is word for word as before, for every outcome, Start's included
- [ ] No code path compares, searches or cuts a stored sentence to decide anything (a test reads the source for it, as the markdown test does)
- [ ] Tests: the carry-over on a store written by main; each outcome's code and sentence; the unknown row

## Contingencies

- `flag: none`: a store change with no change in behaviour.
- After W-J1, so Start's outcomes go in with the rest.
