---
parallel-safe: false
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The board", "The code behind a ticket is one click away"'
---

# W-H2

## High level

**What:** Each ticket's section in the view links the ticket's pull requests, each to its diff. The user (2026-12-03): "we also need the relevant PR in there... I just want to be able to take a look at the code diff by clicking a link." He chose the service looking them up by branch over agents recording them.

**Acceptance criteria:**
- [ ] A ticket's section shows one link per pull request: its number, its state (open, merged, closed), opening the diff in a new tab
- [ ] A pull request belongs to a ticket when it is in a registered repo and its source branch equals the board's branch for the ticket or begins with the ticket's identifier and a hyphen; `MOS-6` never matches a `MOS-66-…` branch
- [ ] Unregistered repos are never asked; one project's pull requests never show on another's
- [ ] Opening the view makes no call to the git host: the list comes from the store and is refreshed behind it, as the status page's gap is
- [ ] No pull request: nothing is drawn. Git host silent or refusing: the last list with its age, and no error on the page
- [ ] Every title, branch name and address from the git host is escaped; a link is drawn only when its address is on the registered git host
- [ ] The README says what is asked of the git host and how often

## Contingencies

- Seen on the first project's board and git host (read-only, 2026-12-03): the single ticket read carries `currentExecutionWorkspace` with `branchName` and `repoUrl`; the ticket list does not. `GET /projects/:id/merge_requests?state=all&source_branch=<branch>` answers with the Reporter token; rows carry `iid`, `state`, `source_branch`, `web_url`, `merged_at`. The diff is `web_url` + `/diffs`. A second pull request for the same ticket came from a branch named `<identifier>-refactor`, which is why the prefix rule exists.
- If matching by prefix needs the repo's whole pull-request list, read it in pages and keep it; do not ask once per ticket per open.
