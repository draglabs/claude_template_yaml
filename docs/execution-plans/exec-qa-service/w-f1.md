---
parallel-safe: false
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"The Release Manager"'
  - path: docs/dev_framework/qa-view-build.md
    purpose: 'section 7, for what a release row shows'
  - path: paperclip-feedback/2026-12-02-release-manager-console.md
    purpose: 'the user''s words on the Release Manager (untracked file; read, do not commit)'
---

# W-F1

## High level

**What:** The Release Manager at `release.<domain>`: a tab per registered release, the approval record, and the service cutting the tag itself and following it to production. ThankMu's Release Manager is the starting point; the user has opened its code and its release jobs to this item (path by message, not in the repo).

**Acceptance criteria:**
- [ ] One tab per entry in `releases` (name, repo, tag form, recipe, what counts as unsettled); a tab shows what is live, what a press would ship, the release name and comment filled in and changeable, and the state of a release in flight
- [ ] A press, from a presser only, records the approval, then checks: the commit is on `main`, is what dev runs, the version is the tab's next, no such tag exists. A failed check refuses with one sentence and the approval is kept as refused
- [ ] The tag is annotated, created with the repo's release token through the `GitHost` interface, its message the release comment and who approved; the read-only token is never used to write and the release token never to read
- [ ] Exactly one write call exists in the git client (create a tag); a test asserts there is no other
- [ ] A second press while a release of that tab is in flight is refused; two presses at once create one tag
- [ ] States `tagged`, `deploying`, `live` (production's status answers with the commit), `failed` with the pipeline's link, read from the git host's pipeline for the tag and the app's production status
- [ ] No release token set for the repo: no button, and the sentence saying so
- [ ] The commit tagged is always the commit dev runs; the form carries the commit the page was drawn for, and a press after dev has moved is refused. There is no choice of an earlier commit
- [ ] Waiting tickets are listed with what they mean for the release and never block: for a release with flags, "ships switched off"; for one without, "ships live", said before the press. "Must release before" is a warning, never a refusal
- [ ] Reads of the git host happen only when the Release Manager is opened or a release is in flight
- [ ] The recipe is a named value with one member, `tag`; an unknown recipe is refused at registration
- [ ] The README lists what carried over from ThankMu's Release Manager and what did not, as W-A1 did for the view

## Contingencies

The release name's notation is the project's (`V x.y.z` for a plugin). Store submissions are not in this item. GitLab first (protected tags, the tag and pipeline calls); another host is another real side of `GitHost`.
