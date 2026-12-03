# FWADR-048: One QA service, owned by the framework, serves every project's QA view

**Status:** accepted; nothing built yet
**Date:** 2026-12-03
**Deciders:** user (framework author) + Template Developer, from a pitch written up by the Moss Films Strategist
**Piloted in:** none yet. Mossfilms is first, ThankMu second.

## Context

[FWADR-042](fwadr-042-qa-view-release.md) made the QA view a module each project builds
in its own stack from [`qa-view-build.md`](../qa-view-build.md), and said the framework
carries no QA code. Two projects built it. On 2026-12-03 ThankMu's view, about 11,000
lines of Python, was read against the guide's roughly 180 requirements and met a little
under two thirds as written. Mossfilms' is another shape in another language, and its
founder met the gap on its first ticket: "What to try" named a button the view did not
have. The guide also moves faster than ports of it: the same day's change of who
handles an Accept had to become a ticket in every project.

The user (2026-12-03): "a single central qa.<wildcard> on the caddyfile… the caddy
detects what you are trying to get, for example qa.moss-films.com gives you the qa view
for moss films… always up to date with how the template dev defines QA should be run."
And: "write it in python as its own template dev owned thing that gets consumed by any
project at draglabs."

## Decision

1. **The QA view is one service the framework owns and runs,** on the precedent of the
   slot supervisor ([FWADR-044](fwadr-044-slot-supervisor.md)). Its code is in the
   template repo under `qa_service/`, and every change to it goes through the Template
   Developer. Specified in [`qa-service.md`](../qa-service.md).
2. **`qa.<project domain>` goes straight to it, and it picks the project from the host
   name.** The user: "qa.thankmu.com goes straight to the central service and it knows
   to open up." A name that is not registered gets nothing.
3. **Sign-in is the domain, a username and a password.** The user: "authentication is a
   username and password that i hand pass to you here specific to that project. its a
   combo of the domain, the un, and the pw." The service keeps a hash, never the
   password.
4. **It runs on the dev server,** not on the slot server. The user: "it runs on the dev
   server, not the ephemeral server with slot supervisor."
5. **It is not built on Django.** ThankMu's view is the reference for what it does. The
   user: "there will be an api configuration and new agreements used to render the
   interface so thankmu can still have its overlay, you do not need to build on
   django." A project keeps its overlay through the service's contract, not by
   keeping its own view.
6. **No project's code goes into the service.** A project supplies facts (a settings
   file), two small read endpoints on its dev site, its harness result in a fixed
   format, and webhooks for what only it can do: run its tests, carry out a release.
7. **The bubble is a thin client.** The user: "the bubble becomes a restful contract
   between qa.<theapp> and whatever has a qa bubble." The service ships its script and
   markup; a project includes one line and gets a window onto the QA view: "I click on
   the bubble on DEV and i get a slice of qa that i can interact with. like a script
   install." The window is signed in by the service's own session, and it has slots:
   "custom links that land into application owned things like the test harness or
   deploy harness."
8. **Harness runs are kept there.** The QA address is "where the test harness is
   queryable/runnable."
9. **The Release Manager is a page of the QA address, `qa.<theapp>/release`, and cuts
   the release tag itself.** It is a page of its own, not part of the view, and a
   project has one host name. The user: "'release' implies it is a different
   program... lets stick with qa.<theapp>/release for the release manager", and:
   "release management is universal...
   holding the release code in dev.<theapp> is confusing to the app: publishing
   releases has nothing to do with the mission of <theapp> but it does have something
   to do with the mission of a QA tool." A press records the approval, checks the
   commit and creates the tag with a per-repo token that can create release tags and
   nothing else. A project keeps only the CI that deploys when a tag appears.
10. **SQLite and a cache.** The user: "we can implement caching and a sqlite database to
    make it nice and fast." The view opens from the last list it read and reads the
    board again behind it.
11. **A chat about the board, which only advises.** A chat bubble in the view answers
    simple questions about what is on the board from the ticket the person names (the
    original ticket and its last comment) and nothing deeper. The user: "no direct
    ability to act, just advise." It is the service's first call to a service outside
    the project's own: Anthropic's API, with a key the project pastes on its settings
    page.

## Honest ceiling

- **Nothing is built.** Every rule here is a specification.
- **Every project's board key and approval webhooks sit in one place.** A fault in the
  service reaches every project. Keys are in files only the service's user can read;
  they are not encrypted at rest in the first version.
- **The view runs ahead of a board that has not synced.** A change like the Accept
  hand-off reaches the view at once and the agents only at their board's next sync. The
  service shows the board's framework commit beside its own when they differ; nothing
  stops a press.
- **No bubble on a dev slot** in the first version: the view speaks for the commit on
  dev, and a slot runs a branch.
- **The Template Developer's wording, not the user's:** the directory name, registration by a file on the server,
  the build order, which dependencies, the four checks before a tag, and the release
  states.
- **The service holds a token per repo that can create a release tag.** Whoever takes
  over the server can tag any commit of a registered repo and so start its production
  deploy. They cannot change code. The user chose this over a release job in each
  project.
- **Ticket text leaves for Anthropic** when a person asks the chat about a ticket: the
  original ticket and its last comment. A project that must not send them leaves the
  key unset.
- **The largest thing the framework runs.** Until it has run for two projects, each
  project's own view stays as it is.

## Consequences

- FWADR-042's "the framework carries no code" no longer holds for the view. Its release
  rules stand (the founder's approval, protected tags, nobody pushes a tag), with one
  change for a project on the service: the service creates the tag, and the project's
  `release` job, its approval webhook and its approval comment on the commit go.
- `qa-view-build.md` stays the statement of what the view shows and does, and is read
  as the service's behaviour. Its per-project build steps go when the first project is
  on the service.
- `QA_BOARD_API_KEY` and the QA git tokens leave the apps' environments as each project
  moves.
- A project's own QA view work stops where the service will replace it.

## Alternatives considered

- **A shared package each project installs:** still one deployment and one upgrade per
  project, and the approval keys stay in the apps.
- **Stay with the guide:** two builds, both off it, and every change ported by ticket.
- **On the slot server beside the supervisor:** the routing was already there, but the
  user placed it on the dev server.
