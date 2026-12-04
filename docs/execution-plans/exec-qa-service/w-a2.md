---
parallel-safe: false
touches:
  - qa_service/
references:
  - path: docs/dev_framework/qa-service.md
    purpose: '§"Addresses", §"A project''s registration", §"Sign-in", §"What the service keeps", §"Settings"'
---

# W-A2

## High level

**What:** The service starts, picks a project from the host name, signs a user in, and keeps a store per project. No view yet beyond a signed-in page that names the project.

**Acceptance criteria:**
- [ ] A missing setting stops the service with an error that names it
- [ ] A registration file and a secrets file are loaded per project; an unknown key is an error; a secrets or data directory readable by another user stops the service
- [ ] The project comes from the host name only: a request for an unregistered name is 404 with no body, and no header, path, cookie or query changes which project is served
- [ ] Sign-in is host name, username and password; the same username on two projects is two users; a session cookie is for its host only, `Secure`, `HttpOnly`, `SameSite=Lax`
- [ ] Passwords are stored as a salted slow hash and compared in constant time; five wrong tries lock the username for fifteen minutes
- [ ] A command adds or changes a user, reading the password from standard input, never from an argument, and never printing it
- [ ] One SQLite file per project; a test shows a request on one host cannot read or write another project's file
- [ ] Every form post carries a token tied to the session and is refused without it or from another origin
- [ ] `/healthz` answers without a sign-in
- [ ] Nothing from a secrets file appears in a log line, an error page or a response; a test greps for it
- [ ] Tests use no network

## Contingencies

A project with several repos carries several `version_url` and `flags_url`: the registration format has `repos` as a list from this item on.
