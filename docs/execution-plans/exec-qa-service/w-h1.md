---
parallel-safe: false
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"Addresses", §"A project''s registration", §"The Release Manager"'
  - path: docs/dev_framework/adrs/fwadr-048-central-qa-service.md
    purpose: 'decision 9'
---

# W-H1

## High level

**What:** The Release Manager moves from its own host name to `/release` on the QA address. A project has one host name. The user (2026-12-03): "'release' implies it is a different program., i dont think i am ready for that yet. lets stick with qa.<theapp>/release for the release manager."

**Acceptance criteria:**
- [ ] The Release Manager's page and every post it makes are under `/release` on `qa_host`, under the QA host's own session: one sign-in, no second cookie
- [ ] Every check of a release press is unchanged: the post gate, the presser check, the rules of a press, the retry that never writes
- [ ] The page cannot be framed by any origin, `dev_origins` included, and the bubble's `Rel` button opens it in the top window; `release_url` is `https://<qa_host>/release` when a release is registered
- [ ] `release_host` is gone from the code, the example registration, the settings page and the README. A registration file that still carries the key loads, the key is ignored, and the log says so once at load; the name it held answers 404 like any unregistered name
- [ ] A session made on a release host before this change is not honoured anywhere
- [ ] The two-project suite still shows one project's releases invisible to the other
- [ ] The README's install steps name one DNS record and one front-door entry per project

## Contingencies

- The live install's registration file carries `release_host` when this deploys; it must load. The Template Developer removes the key from that file after the deploy.
- If a path under `/release` collides with anything the view already serves, stop and say so to the Template Developer.
