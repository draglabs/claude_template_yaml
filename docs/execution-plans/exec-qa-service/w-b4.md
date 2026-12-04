---
parallel-safe: false
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"What is running where", §"A project''s registration" (`repos`)'
---

# W-B4

## High level

**What:** The service knows what each app runs on dev and in production, by asking the app or by the app's build posting it, and shows it on a status page.

This changes the registration format W-A2 fixed: each entry of `repos` drops `version_url` and `flags_url` and gains `board_project`, `dev_status_url` and `prod_status_url` (either may be absent). The README's format section and the `AppSite` interface change with it.

**Acceptance criteria:**
- [ ] The status call is made with the app token and its answer checked against the fixed shape; `app` or `environment` not matching what was asked is a fault shown in words
- [ ] `POST /api/status` accepts the same fields with the project's token, keeps the latest per app and environment, and is refused for an app that is not registered; another project's token is refused
- [ ] An app with a status address is asked, and its answer wins over a posted one
- [ ] The status page, signed in: per app, dev (commit, its date, deployed, latest harness result for that commit) and live (version, commit, published)
- [ ] Dev ahead of live by N commits, from one git host read with the repo's read-only token, kept ten minutes, its age shown; the page opens without waiting for it
- [ ] Accepted tickets waiting for a release, from the board, grouped by the app's `board_project`
- [ ] An app that does not answer shows as not answering, with when it last did and what it said then
- [ ] A registration with three apps, one of them with no status address, is covered by a test
- [ ] The view's header and flags section read the same status

## Contingencies

A session lasts 30 days from sign-in (specification §"Sign-in"); if W-A2 set another lifetime, change it here.
