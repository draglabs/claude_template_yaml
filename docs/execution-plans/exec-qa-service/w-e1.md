---
parallel-safe: true
touches:
  - qa_service/systemd/
  - qa_service/examples/
  - qa_service/README.md
references:
  - path: slot_supervisor/README.md
    purpose: §"Installing on a server", the shape to follow
---

# W-E1

## High level

**What:** What the Template Developer needs to install the service by hand: a unit file, a settings example, a front-door site block per registered name, an example registration and secrets file with no real value in them, and the README's install and register steps.

**Acceptance criteria:**
- [ ] A systemd unit that runs the service as its own user, restarts it, and gives it no more of the file system than its three directories
- [ ] A Caddy site block for one project's two names, proxying with the host name intact; the service writes no front-door file
- [ ] README: install; register a project; add a user; what a project must do on its side (the specification's list)
- [ ] The example files hold placeholders only

## Contingencies

(none)
