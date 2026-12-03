---
parallel-safe: false
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: §"The Release Manager"
  - path: docs/dev_framework/qa-view-build.md
    purpose: section 7, for what a release row shows
  - path: paperclip-feedback/2026-12-02-release-manager-console.md
    purpose: the user's words on the Release Manager (untracked file; read, do not commit)
---

# W-F1

## High level

**What:** The Release Manager at `release.<domain>`: a tab per registered release, the approval record, the webhook, and the two calls the project's job makes back.

**Acceptance criteria:**
- [ ] One tab per entry in `releases`; a tab shows what is live, what a press would ship, the release name and comment filled in and changeable, and the state of a release in flight
- [ ] A press, from a presser only, records the approval and calls the webhook with the approval's id, signed
- [ ] `GET /api/approvals/<id>` with the project's token answers with the approval and the harness result for its commit; another project's token is refused
- [ ] The job's state report moves the tab through releasing, released, refused with its reason, submitted, in review
- [ ] No webhook registered: no button, and the sentence saying so
- [ ] Waiting tickets are listed with what they mean for the release and never block; a tab offers "everything" or "up to what is checked"; "must release before" is a warning, never a refusal
- [ ] The git host is read with the repo's read-only token, only when the Release Manager is opened
- [ ] The service holds nothing that can push, tag or deploy; a test asserts the git client has no write call

## Contingencies

The release name's notation is the project's (`V x.y.z` for a plugin). The first version releases what the webhook releases; what a tab monitors beyond the five states is the project's to report.
