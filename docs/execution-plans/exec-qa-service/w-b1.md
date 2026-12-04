---
parallel-safe: false
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-view-build.md
    purpose: '§"On a Paperclip board: by ticket" sections 1 to 5, §"The comments on a ticket", §"What the view asks the board"'
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The board", §"What a project provides" point 2'
---

# W-B1

## High level

**What:** The signed-in view, read-only: header with the deployed commit, the tickets waiting for the stakeholder with what to try, what was tested (empty until W-D1), and the flags.

**Acceptance criteria:**
- [ ] Tickets carrying `fdr_qa_1` or `fdr_qa_2` on the project's board, longest-waiting first, each with its round and the latest `## What to try` comment; in round two the `## Review` comment folded under it
- [ ] The board is read with the project's key in as few calls as the board allows, comments side by side; a test counts the calls for three tickets
- [ ] The view opens from the last list kept in the store, says its age in words, and reads again behind it; the board down with no list kept shows the guide's one sentence
- [ ] The deployed commit and the flags come from each app's dev status (W-B4's reader; until W-B4 merges, a stand-in behind the same interface); an app that fails is said in words, never guessed
- [ ] Opening the view makes no call to a git host
- [ ] A project whose board key reports more than one company, or instance admin, is not served: the view says so in one sentence and reads nothing else from the board
- [ ] The footer shows the board's framework commit (from its agents' `metadata.framework_commit`, the oldest) beside `QA_FRAMEWORK_COMMIT` when they differ; it refuses nothing
- [ ] Every piece of text from the board is escaped; a test puts markup in a comment and a title
- [ ] Several repos repeat sections 4 and 5 under the repo's name

## Contingencies

ThankMu's view lists by label company-wide. One board company is one project here; if a registration names a ticket prefix, tickets outside it are not shown.
