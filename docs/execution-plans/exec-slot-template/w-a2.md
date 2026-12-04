---
parallel-safe: false
flag: none
touches:
  - slot_supervisor/
references:
  - path: docs/dev_framework/slot-supervisor.md
    purpose: '§"Who owns what"'
  - path: docs/dev_framework/runbooks/slot-onboarding.md
    purpose: 'the steps a project follows; the README''s guide must fit step 5'
---

# W-A2

## High level

**What:** A project installs and reads back its own template through the API with its own token, under a ceiling the server's administrator sets. The README section "A project template" becomes the setup guide a project follows.

**Acceptance criteria:**
- [ ] `PUT /api/projects/<project>/template` takes a gzipped tar of `deploy/slot/` (`slot.yaml` and `seed/…`). The README gives the one command that makes and sends it. A project token reaches its own project only; the admin token reaches any
- [ ] The archive is checked before anything is written: only regular files and directories, only `slot.yaml` and paths under `seed/`, no absolute path, no `..`, no link, a stated limit on each file, on the count and on the whole, checked while reading and not from a header a sender can set
- [ ] The template is checked whole by W-A1's reader, with `slots` at most the project's ceiling. Refused: the answer carries every refusal sentence, nothing changes, and the template installed before still serves. Accepted: it replaces the old one in one step that a crash cannot leave half done
- [ ] `PUT …/template?check=1` checks and installs nothing
- [ ] `GET /api/projects/<project>/template` answers with what is installed: a hash of the upload, when it was installed, `slots`, the ceiling, the services and port names; `not_found` when none is. It never returns `environment` or `env` values
- [ ] The same two verbs exist on the `slot` command for the administrator
- [ ] The projects file replaces the tokens file: per project a token and a ceiling, plus the admin token. Same rules as before (mode 600, token length, all different), read at start. The README shows the shape; the old shape is refused with a sentence that says what changed
- [ ] `GET /api/slots` reports each visible project's `slots` and ceiling beside `max_running`
- [ ] An upload takes the same lock as a start, so a slot never starts from half a template
- [ ] Two-project tests: one project's token can neither install, check nor read the other's template
- [ ] The README's guide, top to bottom: the file, each key with its rule, the seed directory, the upload command, the read-back, what a refusal looks like, how a branch's app joins a slot (unchanged, and said again in full), and what a template cannot do

## Contingencies

- The supervisor's HTTP server is the standard library's; a body is read with a hard limit and a timeout, and an upload must not hold a worker other calls need. If that cannot be had without a new dependency, stop and tell the Template Developer.
- Tokens never appear in a log, an answer or an error, as today.
