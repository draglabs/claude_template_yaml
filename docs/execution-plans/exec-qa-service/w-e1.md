---
parallel-safe: true
touches:
  - qa_service/Dockerfile
  - qa_service/examples/
  - qa_service/README.md
references:
  - path: slot_supervisor/README.md
    purpose: '§"Installing on a server", the shape to follow'
---

# W-E1

## High level

**What:** What the Template Developer needs to install the service by hand: a container definition, the run command, a front-door site block per registered name, an example registration and secrets file with no real value in them, and the README's install and register steps.

**Acceptance criteria:**
- [ ] A `Dockerfile` that runs the service as its own non-root user, and the documented `docker run`: restarted by Docker, on the front door's network with no published port, a memory limit, and no more of the host than its three directories, all writable by it. The user: "you will install the service by access the server directly and launching the service on a docker." The first install (2026-12-03, mossfilms) was made this way by hand; its definition is in this item's contingencies
- [ ] A Caddy site block for one project's two names, proxying with the host name intact; the service writes no front-door file
- [ ] README: install; register a project; add a user; what a project must do on its side (the specification's list)
- [ ] The example files hold placeholders only

## Contingencies

The install made by hand, to be replaced by this item's files: image from `python:3.12-slim`, user id 10001, `QA_LISTEN=0.0.0.0:8080`, the three directories mounted from `/etc/qa-service/projects`, `/etc/qa-service/secrets` and `/var/lib/qa-service`, all writable and owned by id 10001 (the settings page rewrites the registration and secrets files), the last two mode 700, container name `qa-service`, memory limit 1 GB. The front door there is one shared Caddy container that reaches each site by container name, so the site block is `reverse_proxy qa-service:8080`. That Caddy has no rate-limit module; say in the README what limits sign-in tries instead (the service's own lockout) and what does not.

CI (W-E2) is on hold by the user's word: "we will hold off on CI for now".
