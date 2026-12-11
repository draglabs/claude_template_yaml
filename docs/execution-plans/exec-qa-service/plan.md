# The central QA service: one service for every project's QA view

## Executive summary

**Mode:** orchestrator

**Goal:** Build the QA service of [FWADR-048](../../dev_framework/adrs/fwadr-048-central-qa-service.md), specified in [`qa-service.md`](../../dev_framework/qa-service.md), under `qa_service/` in this repo, with mossfilms as its first project.

**Scope:**
- Host routing, sign-in, the per-project store
- The board shape of `qa-view-build.md`: read-only, then notes and presses
- The bubble, harness runs, the Release Manager
- Install files (unit, settings example, front-door snippet) and a README

**Out of scope:**
- Installing or changing anything on a server (the Template Developer, on the user's word)
- Any change in a project's repo (each project's own tickets)
- The bubble on a dev slot; secrets encrypted at rest; a page to manage users

**Success criteria:**
- Every W-item `done`: merged to `main` with its tests green
- The Template Developer has installed it on the dev server and the user has pressed "QA complete" on a real mossfilms ticket through it

## How this plan runs in the template repo

Items started before 2026-12-04 (through W-H4 and W-H6) ran the earlier cycle: a Reviewer before the merge. Items started from W-H8 on run the local cycle of [FWADR-049](../../dev_framework/adrs/fwadr-049-local-cycle-qa-then-refactor.md):

- **Build behind a soft switch, self-test, merge.** This repo has no dev instance, so a feature ships behind a per-project switch on the settings page (W-H8), off by default; an item marked `flag: none` builds without one. The Executor answers the two self-test questions with evidence; on that and the gate green the Orchestrator merges the item's PR itself. The PR is the record; nobody is asked to read it first.
- **The gate is `python3 -m unittest discover -s qa_service/tests`** (with the three pinned packages) and the Node tests under `qa_service/tests/js/`. There is no CI yet (W-E2 is on hold), so the Executor runs the gate and the Orchestrator runs it again before the merge.
- **Practical QA after the merge.** A fresh QA subagent runs `main` at the merge commit in a worktree, over HTTP on localhost, switches the feature on and works it; it reads no code. The Orchestrator decides pass or fail from its evidence. A fail is fixed forward by a new PR (`w-<id>/fix-<n>`).
- **QA uses the try harness** (`qa_service/tools/try/`, README "how to try it", W-H13): one command starts the service with stand-in board, git host, apps, webhook and model on made-up hosts behind a TLS front, a token-guarded control changes the board and the clock, and a browser helper opens a signed-in page. A builder adds what QA needs for its item to the harness. The bullets below are what the harness now does for a pass.
- **A page is tried in a real browser** (Playwright's Chromium, installed in the pass's own venv with its own `PLAYWRIGHT_BROWSERS_PATH`, so two passes side by side never share one). What the passes so far needed:
  - The service runs with the stand-in board behind made-up hosts (`qa.<project>.example.test`) and a self-signed TLS reverse proxy; Chromium is started with `--host-resolver-rules="MAP *.example.test 127.0.0.1:<port>"` and `ignore_https_errors`, so the page has an https origin with no port (the session cookie and the Origin check need one).
  - Headless Chromium does not change `visibilityState` when a tab is hidden; a hidden tab has to be emulated.
  - Waits are real time (a 20 s poll, a 120 s give-back, a 600 s finish), so a browser pass takes far longer than an HTTP pass; give it the time.
- **One refactor pass after QA passes,** by a fresh Refactor Developer, landing by its own PR after QA tries its branch; it removes the item's switch last.
- **Statuses:** `pending`, `in_progress`, `merged` (on main; QA or the refactor pass outstanding), `done`.
- **Status changes ride in a PR.** No direct push to `main`: `in_progress → merged` rides in the item's own PR, `merged → done` in the refactor PR (or, when the pass changes nothing, in the next PR that lands).
- **The live install on the servers is the Template Developer's step,** after the item is done, reported here under Notes. For a switched feature it is installed with the switch off and switched on per project.
- **Not the Orchestrator's:** `docs/dev_framework/`, `.claude/hooks/`, `paperclip/`, `scripts/`, the ADR and the specification. A W-item that finds the specification wrong stops and says so to the Template Developer.
- **No secret, password, token or server address** in the repo, a fixture or a log. `paperclip-feedback/` is never committed.

| W-id | Title | Effort | Markers | Status | Branch | Blocked by |
|------|-------|--------|---------|--------|--------|------------|
| W-A1 | [What carries over from ThankMu's view, and the layout](w-a1.md) | S | 🔍 | done | w-a1/thankmu-carryover-layout | — |
| W-A2 | [The service's frame: routing, registration, sign-in, store](w-a2.md) | M | ⚠️ | done | w-a2/service-frame | W-A1 |
| W-B1 | [The view, read-only](w-b1.md) | M | — | done | w-b1/view-read-only | W-A2 |
| W-B2 | [Notes and the presses](w-b2.md) | L | ⚠️ | done | w-b2/notes-presses | W-B1 |
| W-B3 | [Where a pressed ticket is, and three things from ThankMu's view](w-b3.md) | M | — | done | w-b3/pressed-state | W-B2 |
| W-B4 | [What is running where: the status call, the post, the status page](w-b4.md) | M | — | done | w-b4/status | W-A2 |
| W-B5 | [The settings page](w-b5.md) | M | ⚠️ | done | w-b5/settings | W-B4 |
| W-C1 | [The bubble](w-c1.md) | S | — | done | w-c1/bubble | W-B1 |
| W-D1 | [Harness runs](w-d1.md) | M | — | done | w-d1/harness-runs | W-A2 |
| W-E1 | [Install files and the README](w-e1.md) | S | — | done | w-e1/install | W-A2 |
| W-E2 | [CI for `qa_service/`](w-e2.md) | XS | — | pending (on hold: the user, 2026-12-03) | — | W-A2 |
| W-F1 | [The Release Manager](w-f1.md) | L | ⚠️ | done | w-f1/release-manager | W-B4, W-B5 |
| W-G1 | [A second project with no code of its own](w-g1.md) | S | — | done | w-g1/second-project | W-B2, W-F1 |
| W-H1 | [The Release Manager at `/release` on the QA address](w-h1.md) | S | ⚠️ | done | Orchestrator (template orchestrator) | W-G1 |
| W-H2 | [A ticket's pull requests, linked to their diffs](w-h2.md) | S | — | done | Orchestrator (template orchestrator) | W-G1 |
| W-H3 | [The view's tickets under one tab per board project](w-h3.md) | S | — | done | Orchestrator (template orchestrator) | W-H2 |
| W-H4 | [A press the board is slow to answer settles by itself](w-h4.md) | S | ⚠️ | done | Orchestrator (template orchestrator) | W-H3 |
| W-H5 | [The board chat](w-h5.md) | M | ⚠️ | done | Orchestrator (template orchestrator) | W-H3 |
| W-H6 | [Markdown from the board is drawn as Markdown](w-h6.md) | S | ⚠️ | done | Orchestrator (template orchestrator) | W-H3 |
| W-H7 | [The open view keeps itself current](w-h7.md) | M | ⚠️ | merged | Orchestrator (template orchestrator) | W-H4 |
| W-H8 | [Feature switches on the settings page](w-h8.md) | S | — | done | Orchestrator (template orchestrator) | W-H4 |
| W-H9 | [A closed ticket's rundown is read, and cleared, on the view](w-h9.md) | S | — | done | Orchestrator (template orchestrator) | — |
| W-H10 | [A ticket's stay in a round is not moved by a comment](w-h10.md) | S | ⚠️ | done | Orchestrator (template orchestrator) | — |
| W-H11 | [Accepted tickets in an Archive sub-tab, reopened by a note](w-h11.md) | M | — | merged | Orchestrator (template orchestrator) | — |
| W-H12 | [How long a ticket has waited is not understated; a malformed board answer is refused in words](w-h12.md) | XS | — | done | Orchestrator (template orchestrator) | — |
| W-H13 | [A try harness in the repo, so a QA pass does not build its own](w-h13.md) | S | — | done | Orchestrator (template orchestrator) | — |
| W-H14 | [Text from every outside source is made well-formed where it enters](w-h14.md) | XS | — | done | Orchestrator (template orchestrator) | — |
| W-H15 | [A note that rode a press which never landed is given back, not recorded as sent](w-h15.md) | S | ⚠️ | done | Orchestrator (template orchestrator) | — |
| W-H16 | [A press known to have landed stands as done even when its comment was lost](w-h16.md) | XS | — | done | Orchestrator (template orchestrator) | — |
| W-J1 | [The Start press, on today's page](w-j1.md) | S | ⚠️ | done | Orchestrator (template orchestrator) | — |
| W-J2 | [A code column on the press record, in place of stored sentence endings](w-j2.md) | S | — | done | Orchestrator (template orchestrator) | W-J1 |
| W-J3 | [The try harness for the rebuild: tickets with no label, blocked-by links, goals, and the three gaps](w-j3.md) | S | — | done | Orchestrator (template orchestrator) | — |
| W-J4 | [The service reads a project's open tickets with no label, and its goals](w-j4.md) | M | ⚠️ | merged | Orchestrator (template orchestrator) | W-J3 |
| W-J5 | [Each tab is a board of six lanes](w-j5.md) | L | ⚠️ | done | Orchestrator (template orchestrator) | W-J1, W-J4 |
| W-J6 | [A card names its phase; the board narrows to one](w-j6.md) | S | — | pending | — | W-J5 |
| W-J7 | [A planning ticket and what it became link both ways; a board identifier is a link](w-j7.md) | S | ⚠️ | pending | — | W-J4 |
| W-J8 | [A floor under the board reads a request can cause](w-j8.md) | S | ⚠️ | done | Orchestrator (template orchestrator) | W-J1 |
| W-J9 | [A press on its way says so](w-j9.md) | XS | — | done | Orchestrator (template orchestrator) | W-J1, W-J2 |
| W-J10 | [The feature switches are first on the settings page](w-j10.md) | XS | — | done | Orchestrator (template orchestrator) | — |
| W-J11 | [A refused press repeated at once is answered from the last refusal](w-j11.md) | XS | ⚠️ | done | Orchestrator (template orchestrator) | W-J9 |
| W-J12 | [Ask the team and Open to answer open a panel with a notes box](w-j12.md) | S | — | pending | — | W-J5 |
| W-J13 | [The view keeps itself current, always (`self-refresh` removed)](w-j13.md) | S | ⚠️ | pending | — | W-J5 |
| W-J14 | [Start is a press, always (`start-press` removed)](w-j14.md) | S | — | done | Orchestrator (template orchestrator) | W-J5 |
| W-J15 | [The Archive is part of the board, always (`archive` removed)](w-j15.md) | S | — | pending | — | W-J5 |
| W-J16 | [The six lanes are the only full page (`lanes` removed; the window by the shared code)](w-j16.md) | L | ⚠️ | pending | — | W-J13, W-J14, W-J15 |

## Notes

### W-J14 — 2026-12-11

`start-press` is gone; Start is a press on every project. Built, QA'd, passed by its Refactor Developer and QA'd again on its branch before the merge (the plan's cycle since the no-switch ruling). A board with no `fdr_start` ticket (every real board at the merge) is as before: 92 page captures a side identical to the live commit, counts identical but for ONE `labels` call an hour on a board that was not already asked hourly (measured over three hours: 307 calls → 308). A forged Start is refused at three checks with no board call; a presser's note on a Start ticket is his alone; a store with the old switch row opens clean and the install presses and writes nothing. **For the installer: after a board first gets the `fdr_start` label, Start tickets show within an hour, or at once after a restart of the service; with the lanes, at the second refresh after the open list first holds one** (the open list shows the unknown label and the labels are asked once). The try harness makes a label on its stand-in board: `board {"project":…,"label":"fdr_start"}`. Merged with one wording point open, on the lanes only, for W-J16: right after Start is pressed on a card that waits on an open blocker, the card's waits-for box keeps "Once started, it begins by itself when that one closes." beside "Start posted…" until the lists are next read (up to a minute); then it says "It starts by itself when that one closes." (the box is not part of what the press redraws). The same staleness was on main with its own wording.

### No switches until the new structure is live — 2026-12-10

The user (spec `b217d11`): "make the new structure irreversible… no new switches, and the existing ones (lanes, Start, auto-refresh) get removed, with their features on for good. Don't keep the old layout around as a fallback. Delete the code it leaves behind." The Template Developer reads `archive` as included. FWADR-049 decision 4a is set aside for this service for that time.

**The cycle changes for this plan.** Every item is `flag: none`. An item is built, gated, QA'd in a real browser and passed by its Refactor Developer (the security review, with QA of that pass) ON ITS BRANCH with `main` merged in; one PR carries all of it and merges only when all of it has passed. So `main` is always the next image, and an item that has not passed is not on it. Fix-forward becomes fix-on-the-branch; the retry caps are unchanged. Rollback after an install is the previous image and the W-J2 step; nothing is turned off.

**Order.** W-J5's refactor pass (the last work behind a switch) → W-J13 and W-J14 (in parallel: the refresher; the Start stage) → W-J15 (when the live check of reopen-by-comment is in) → W-J16 (deletes what they leave; the window by the shared code) → W-J12 → W-J6 → W-J7. W-J4's switch-kept status, W-H7's, W-J1's and W-H11's end with the item that removes their switch; each then reads `done`.

**Not ready to be always on, as known at the ruling:** the Archive (the live check; the user has never used it on the real board); Start's board side (the Template Developer confirms no board is half-way); on the lanes, Ask the team and Open to answer outside Planning lead to the board until W-J12, no phase until W-J6, identifiers are text until W-J7. The user has seen none of the four on the live service: with no switch, his first look is the install, or the try harness before it.

Superseded by this: "a soft-switched feature stays `merged` with its switch kept until the installer's word"; the claim "for the item that removes `lanes`" about the bubble's window is W-J16's criterion now; the lanes' "switched under an open page" handling (fix-1's F1, "reload to see the lanes"), the start-off wording and the ten-seconds sentence are deleted by W-J13 to W-J16, not kept.

### W-J11 — 2026-12-10

`flag: none`. A press that left no record (the board refused the update, or the press's own read failed) is remembered in memory per project, ticket and kind (`qa/refusals.py`, capped at 1000, lost at a restart); the same press inside `fresh.REFUSED_FLOOR_S` (5 s; 1 s on a try run) is answered with the refusal, its age, and that pressing again in a moment asks the board again, with no board call. Never floored: another kind, another ticket, a first press, anything after the floor; a press that leaves a record drops the entry. A 400, 404 or 422 refusal drops the kept ids, so the press after it looks them up and reaches the board: floored answers start from the third. Measured, 20 refused presses in a burst: 60 calls → 3, and with a 422, 79 → 7. With it: `wellformed.usable_id` refuses an id over 1000 characters before it scans (a clean id that long was accepted before; real ids are 36); Delete this draft and Save the change on a draft another request is sending say so (Save the change said "That draft is not there" and lost the edit silently; the edit is still not kept: a second draft could post the words twice). Judged inside the ruling, for the spec's owner to confirm: a held press pressed again whose own read fails is floored like any failed read (its watch goes on under its own floor); a board mended by another hand inside the 5 s still waits them out.

Refactor and security pass (QA passed its branch; `done`). Three ways a floor could last too long or answer stale, fixed: the memory was timed on the wall clock (a clock set back stretched a floor: now `services.monotonic`); a harness period could exceed 5 s (capped); Accept refused, then Accept-keep-the-flag held, then Accept inside 5 s was answered from the stale refusal (any change to the round's record now forgets every kind of that round). The rule for a 400/404/422, exactly: the refusal drops the kept ids and is remembered only when the press that got it looked up itself every id it sent, so the first two presses reach the board, or three when the page's own read of the lists falls between them (QA saw both: two in three timed runs, three in an earlier one); after that at most one per 5 s, counted from the last that reached the board (QA: a press exactly 5.00 s after was floored, the next reached it). The repeat now reads "The board refused QA complete on NTH-1 2 seconds ago, so this press did not ask it again; pressing again in 3 seconds or more asks it." A stranded draft claim cannot happen (hammered: 10 threads, 300 drafts, one end each). Left, wording only: the repeat still carries the first refusal's "so it can be pressed again" before it; the README says "three in a browser" where two is as common: the next item that edits the README's recipe corrects both.

### W-J5 — 2026-12-10

Behind `lanes` (kept, off). At 1100 CSS pixels and above (`lanes_page.WIDE_PX`, from six columns of about 160 px) each tab is six equal lanes of cards with no horizontal scroll; below it the page is the stack. Today's sections are drawn ONCE: one media query lays them out as the stack when narrow, and when wide hides them but the open card's, which is a fixed panel on the right; a card carries no form or id of its own (its Start and Accept are the section's own form's buttons), so nothing is duplicated and typed text survives a resize. In the overlay no board is drawn: that page is byte for byte `lanes` off. The open card is in the address (`card=`), drawn with script off, closed by Esc or Close with focus back on the card. `lanes_page.boards(...)` is the card model; `view.LanesIn` and `handlers/lanes_part.lanes_in` are the one place the page and the poll take it from; each board is a W-H7 unit. Cost: no call beyond W-J4's two. Ruled: the tab counts are the board's in both layouts; Ask the team, and Open to answer outside Planning, are W-J12, and until then those cards say "Open on the board" / "Answer on the board" and open the ticket there; "not picked up" only when the row's `startedAt` is null AND this service saw no run; "slow" from this service's own sightings (the runs read keeps runs only while a pressed ticket has a section). Deviations from the drawing, accepted: no "Landed today, cut by …, n acceptance criteria" line and no "New on the board" / "Second time in QA" chips (nothing kept says them); a held press says an absolute time, so the version does not move every second; chips are plain outlined words; the grey ground only behind the board. Found, older than this item: after a press whose "where it is" line is pending, W-H4's watch draws the block again without the result sentence and focus falls to the page. QA in two passes: the board read-only; then the open card, presses and self-refresh.

QA on `84cd53b`: pass 1 (the board read-only) passed; pass 2 failed with three faults, fixed forward (fix-1, retry 1 of 3): `lanes` switched off under an open page left no tickets (the layout class and card marks live outside W-H7's units: the page and fragment now carry `data-qa-lanes` and the script unlanes in place; switched ON under a page drawn without it, the page says to reload and stops asking); focus fell to the page when the focused card's own lane changed (a card part whose control has the focus is kept, the board held); a press on a ticket that had left answered off screen (the sentence is drawn where he pressed). With it: a click on the board outside the panel closes it (ruled; in the design note); no redraw of a held block's card with nothing new; `card=` in the address at every open; a card's lines clamped to four; a status neither open nor closed counted among the unreadable rows; Close is a button; the lanes' closing lines only when true; with `start-press` off a Not started card says so; disabled secondary buttons readable. Open, for the spec's owner: with `start-press` off the head still says and counts "n to start". For the refactor pass (ruled): focus goes to the redrawn section's heading when the pending watch redraws a pressed section with no result sentence.

**Claim for the item that removes `lanes` (the user's ruling on the bubble's window, spec `8e599c0` §"The bubble's window follows the new flow and gains nothing else"):** the window keeps the stacked list and gains nothing new (no team lanes, no team summary); it is updated only as far as the new flow needs (the new states, the Start button). No compatibility layer and no special case to keep it alive: once `lanes` is no longer a switch the window is the stacked list drawn by the SAME code and the SAME count as the narrow page (so the bubble's 10 against the page's 11 goes away), not a kept copy of the old page. While `lanes` is a switch, the overlay being byte for byte `lanes` off is the switch's off state and stands. W-J6 (the phase, the filter), W-J7 (links) in the stacked list are the flow's own states and are in; W-J12's panel is not drawn there.

Refactor and security pass (`done`; the switch goes with W-J16). Security: a board row's identifier could aim "Open on the board" anywhere on the board's own origin: every ticket link now quotes it as one path segment; bidi override characters in a title or holder could reverse the service's own words: board text on cards is isolated; the card's Accept turning into "Open to accept" when a draft is saved elsewhere is pinned by tests. Rulings built: with Start off the head says "n waiting to be started" and leaves them out of the number (deleted again by W-J14); focus goes to the ticket's title when the watch redraws a pressed section (the one change to today's page, accepted). Slow needs six hours in the lane as well as no run for six hours (kept). Cost at 500 cards: page 455 KB / 76 ms, a poll 162 bytes / 48 ms, no board read in any. QA of the branch failed twice: first, a card's Start under a held press with self-refresh on lost its sending state (the button, turned off, lost the focus; that released a held board, which was redrawn over it): fixed, a board with a press of one of its cards on its way is not drawn. Second, and merged with it open by the user's ruling (option A): **for W-J13:** after a press from a card is answered the page puts the focus on the card's answer sentence, and the board is then held "while you are in it" for as long as it rests there, so another hand's change (and the pressed ticket's own move) is not drawn until he leaves the card; on today's page the same draws at once. The rule to build: focus the PAGE placed on an answer is resting, as the section heading is: the board is drawn under it and the focus put back on that ticket's card in its new place, or on the board's head if it left; focus he moved himself holds the board as today. Looks, only where an item already edits the line: the chat button floats over the right-hand lane's cards; the Blocked lane's head wraps to two lines; a stopped card titled "Waiting on its child ticket" says "nothing will start it by itself"; a missing space in "StrategistRead earlier; may be old."; after a failed card press at wide width the "No answer came back" note is in the hidden section (W-J16's criterion).

### W-J9 — 2026-12-10

`flag: none`. While a press's request is on its way, a line by the buttons says the pressed button "is on its way to this service" (the buttons were already disabled); a screen reader is told once, through the foot bar's live line when `self-refresh` is on and the page is asking, else through the section's own line. A request that fails gives the buttons back with "it is not known whether it was sent", his text still in the box, nothing retried. `showSending(form, button, deps)` in `view.js` is the one function, for the lanes' cards too. Run it again is a plain form post: it gets the line on submit, and a second press while the first is on its way is now blocked (a double click sent two posts before). With it: Notify and Send to team make no board call when there is nothing to send; a settle made by the service's own read marks a change (one extra read of the lists per settle, shown not to chain); the settings page says the view follows a switch within the lists' floor, the number from `fresh.lists_floor_s`. Changed on the way, for the refactor pass to weigh: an empty Notify on a ticket whose given-back press has since landed no longer reads the board to say so; a section whose press is on its way is not marked held back; a disabled Accept or QA complete button still looks active (today's CSS).

Refactor and security pass (QA passed its branch; `done`). Found and fixed: a second form of the same ticket pressed during a flight got a false answer ("Draft deleted. Nothing had gone to the team." while the note was posted): every form of the section, and the ticket's card button on the lanes board, is off for the flight; Run it again could be left dead after a stopped load (back after 30 s and on every `pageshow`); failure sentences stacked (one now); a disabled primary button is grey `#4a4a4a` with white text (8.9:1), no pointer; the sending line is as the "pressed by" line. **The bound on reads a settle can cause:** a press record is settled by the service's own reads at most three times in its life, each one read of the lists; only a presser's unanswered press makes such a record; a viewer can cause none. Claims, not built: `store.delete_drafts` ignores a claim, so from TWO TABS Delete this draft can still answer "Nothing had gone to the team" for a note Notify is sending (proposal: refuse a claimed draft); focus is lost when the pending watch swaps a pressed section that has no result sentence (W-H4's rule, older). Seen by QA, not against a criterion: disabled SECONDARY buttons (Save note, Save the change, Delete this draft) keep the browser's default pale look, about 2:1. README now carries the Finish this press recipe (`slow [2,5000]`, press, clock +700, read).

### W-J4 — 2026-12-10

The service reads the company's open tickets and its goals, behind `lanes` (ships off; no page change in this item). Cost, accepted by the Template Developer: ADDING to today's reads, two calls a refresh, +120 calls and about 9 MB an hour with a page open on the live board (29 rows, about 5 KB a row); off, nothing. Replacing the per-label lists with the one list would be 60 calls an hour fewer than today but reworks how a stay ends (a list cut at its limit cannot end one) and rests on a board behaviour never read live: a claim, not built. No read per ticket is made. Kept per ticket, from the list row only: project and tab (the tab today's view gives a labelled ticket, so a ticket with no project or in an unregistered board project is kept), status, holder's name, labels, the open blocker (`unresolvedBlockerCount` with `reason` `active_dependency`; a child is not one) and its name, goal, whether a run is active, the lane and since when ("at least" for an unlabelled ticket, exact in a stay). `lanes.lane_of` is the spec's table; two lane labels on one ticket follow the ruled order `fdr_blocked`, `fdr_question`, `fdr_qa_2`, `fdr_qa_1`, `fdr_start`, `lead_review`, and the ticket names them all. A list that comes back full is kept as such. For W-J5 (rulings of 2026-12-10): "not picked up" from the row's `startedAt` if the stand-in and the board's behaviour bear it out; "slow" = no active run and the last run known (the existing runs read, else own sightings) older than six hours, and nothing said where neither knows; a field added to the kept ticket with a default resets no stay.

Refactor and security pass (QA passed its branch): what a bad board answer can make the service keep is bounded (a title or name cut at 300 characters, an id over 100 not used, a ticket's lane labels plus 12 others, 200 goals, no more rows read than were asked for); tickets kept under another prefix are not this board's; each of the two reads keeps its own last good value and its own reason; a bare row that is no object is counted; a ticket that fell off a FULL list is remembered (`Kept.absent`, never drawn) so its stay goes on when it returns. `lane_of` was checked against the spec's table row by row. The fixed agent names live in `qa/agent_names.py`. The switch `lanes` is kept. Claims, not built: `wellformed.usable_id` scans every character before any length check (a 3 MB id in any list costs about 1.6 s of CPU per read; W-H14's shared reader, switch on or off; proposal: a length check first); more than 200 goals are cut with nothing said (W-J6). README: calls a refresh are 9 off and 11 on with the standard try data, not 8 and 10 (the difference of 2 holds). Harness, small: `filler` adds rows after the originals, so it cannot cut a ticket off a full list.

### W-J2 — 2026-12-10

The press record carries a code for how the press ended (`presses.outcome`, one list `presses.OUTCOMES` of 14), `flag: none`, no words changed: of 1,377 tests that produce a page, 1,376 gave the same bytes before and after (the one a thread order in a settings test), and over 10,890 press rows read in that run the code agreed with the old sentence ending every time. The six places that decided by a stored sentence's ending read the code; a test reads the source and fails if one returns. An existing store gets its codes once, on open, from the sentences it holds; a row no rule wrote is `unknown` and behaves as before. Exempt by name: `presses.person_words`, which words a press that is still held (it has not ended). Start's `waits_on` is unchanged.

Refactor and security pass (QA passed its branch; `done`): across 29,280 rows in main's format and 9,216 newly ended presses the old and new code judge alike. One change in behaviour, kept as a fault fixed (ruled): on the old code a kept board answer that happened to END with one of the four endings (it holds the ticket's own title and description) chose the sentence; a new press is judged by its code. A row with no code is read by its sentence, never as "no ending". The guard test could be fooled seven ways and now refuses them, templates and the page script included. **Rollback, for the installer (ruled: the documented step, no trigger):** an image older than W-J2 runs on the store; before an image with W-J2 starts again, `update presses set outcome = null` on each project's store, or a press the old image settled keeps a stale code. QA followed the step; without it the page it could reach read the same, and the case of an old image settling a press as done could not be made in the harness (untested). Harness, small: no recipe for an older commit on a newer store; `upgrade` sets the run's clock to 0 against stored press times.

Fix-1, from the live install of `24a3374` (2026-12-10): the carry-over gave seven of the nine live presses `unknown`. Cause: a landed press keeps the board's answer cut at 2000 characters, the carry-over called a row `landed` only if that text parsed as JSON, and a real board answers with the whole ticket (the try harness's stand-in answered with a 40-character stub, so no test saw a cut answer). Nothing reads `landed` or `unknown`, so no page changed. Fixed: an answer starting with `{` and exactly at the kept maximum is the board's (a superseded row with one landed and its ticket later came back into the round: `landed`); the sentence an image wrote for fifteen hours on 3 December ("the board's answer was lost; the ticket no longer carried <label>", 66 or 70 characters) is `label_gone`; rows carried as `unknown` are carried again on each open, only a changed code written, so the live store corrects itself at the next install with no step. Harness: `board answers_whole` makes the stand-in answer an update with the whole ticket. Correction: the "100,000 rows in 0.46 s" of the refactor pass is in no file; measured, a first open of 100,000 rows is about 1.2 s on main and on the fix alike.

### W-J8 — 2026-12-10

A floor under the board reads a signed-in request can cause, `flag: none`. Measured on a live run: 100 section requests fell from 200 board calls to 0, 30 opens from 200 to 2. The lists floor is 10 s, not the 15 proposed: the pending watch waits 12 s between two of its asks and the held watch 10 s, and a floor longer than a wait would answer the watch from an old read. One ticket: 5 s, per press row. A press is never floored; his own press, note sent or switch changed lifts the floor once (`refresher.changed`). A new GET that wants a read calls `refresher.read_asked`, never `read_behind`. Not floored, and not the board: the apps' status addresses at each open (the Release Manager follows a release from a fresh read) and the git host's `release` and `follow` steps at each presser open of `/release`. It changed one rule of W-H7's poll: the poll skips only while a read that includes the board step is in hand. Rulings (Template Developer, 2026-12-10): the 10 s floor and the poll rule are accepted. Claim for a later item, not built: a floor on the apps' status addresses and on the git host's `release` and `follow` steps that applies only while no release is being followed. Refactor and security pass (QA'd on its branch): a presser could turn the floor off: every press the board refused, every held press pressed again, every refused finish and every switch toggle lifted it (20 posts and 20 opens: 20 reads of the lists). Now an event that costs nothing to repeat lifts the floor at most once a floor; a press that left a record, a note sent and a settle lift it every time. Measured after: 1 read of the lists for the same 20 posts. A failed read keeps its full claim (a shorter one asks a struggling board more often): after an outage the good list is back within about 10 s. Known limit, accepted by the Orchestrator from QA's evidence: a switch turned off and on again within 10 s shows its effect one floor later (about 11 s), with nothing said meanwhile. Rulings on its claims (Template Developer): Notify checks there is something to send before its confirm read, and a settle by the service's own read marks a change: both in W-J9; a refused press repeated at once: W-J11.

### W-J3 — 2026-12-10

The try harness for the rebuild, `flag: none`. `--with w_j3` adds the tickets the lanes need (no label, held by each fixed agent name, another agent and nobody, in every open status; blocked by an open and by a closed ticket; waiting on a child; goals; a closed planning ticket and its `Cut from` ticket), the company's open list and the goals on the stand-in, shaped to the rows the Template Developer read on the live board on 2026-12-10 (label rows carry the same keys as open-list rows; `blockerAttention` in full; `blockedBy` only on the single read, `[]` with no link; the list's description cut at 1200). One blocked-by table feeds the row, the single read and the Start press's re-read. The three gaps are closed: `front {"hold":…}` holds a request up to 110 s, `round: "none"` takes the labels off, the README says what a hidden tab and a screen reader are in the harness. The browser helper launches full Chromium (`channel="chromium"`): the headless-shell build drew no animation frames on this machine, so every click waited for ever. Shapes the stand-in had to choose beyond the read are listed in the README for checking against a live row when one exists (`activeRun`'s fields, a goal).

Fix-forward 1: a read-only control action `get` reads the stand-in board as the service is given it (not counted); the front's count of held requests survives later calls and a second hold is refused. Refactor and security pass: one silent connection could wedge the TLS front (the handshake is now made in the connection's own thread); a labelled ticket set to nobody or no goal kept a stale label-list row; tests that held made-up shapes as the board's are marked as the stand-in's own, and the README lists what was read on the live board and what was made up. The control refuses without the exact token, all ports are loopback only, run files are private, `stop` signals only its own process, nothing of the harness ships in the image. Left for a later harness change, small: `opened.ticket` needs the ticket's tab on view (the README's held-press example lacks `show_tab`); a `scenario` call resets the board's settings; the misspelt-key refusal does not name the key.

### W-J1 — 2026-12-10

The Start press, behind `start-press` (ships off). A ticket carrying `fdr_start` is a stage "Not started", first in its project's tab and counted; Start posts `Start` and his notes, clears the label, and sets `in_progress` only when the single read's `blockedBy` holds no open blocker (open: not `done` or `cancelled`; confirmed on the live board by the Template Developer). A row's `blockerAttention.unresolvedBlockerCount` says on the page that it waits on another ticket; that count is also 1 for a ticket waiting on a child, which is not in `blockedBy`, so the press starts such a ticket. Accepted choices: a ticket with `fdr_start` and a QA label shows in its QA round only; Start tickets' comments are not read; they are off the release page; a pressed Start with an open blocker and no run says that is as it should be. For the refactor pass: the redrawn section says both outcomes ("started, or waiting on its blocker"); it is to say which.

Fix-forward 1 (QA failed the merge on two faults): a Start whose update landed but whose comment was lost vanished with its note, because the landed check refused a press with no agent; with no blocker it now stands as done with the remark and the note back as a draft (W-H16), at the cost of one read of that ticket while such a Start is held. With an open blocker the press wrote only the label, which cannot be told from another hand, so it stays W-H15's case; with no note it is said once at the top of the notes block for a day. The outcome is kept on the press record as data (`waits_on`: null not a Start, empty wrote `in_progress`, a list the open blockers at the press) and the pressed section says which, as of the press; the stage line moved from the ticket's head to the top of its block. Start refuses when `fdr_start` is off the ticket at its fresh read. "Waits on" is said only for `blockerAttention.reason` `active_dependency`. Claim, not built (Template Developer: may ride with W-J9 or W-J2): Accept and QA complete on a ticket moved by another hand, with no note, also leave the page silently.

Refactor and security pass (QA passed its branch): with the switch off, three posts from a stale page still reached the board or the store for a Start ticket (a note sent as a comment, a draft saved, a finish sending the label change and `in_progress`); the Start stage is now no round of the page while off. A `blockedBy` entry that is not a ticket's row refuses the press instead of being passed over. A blocker's name from the board is said only when it has a ticket name's shape, else "another ticket". A lost blocked Start is said at the head of the page on every tab for a day, with a link to the returned note when one rode along. The stage line is as of the press ("Start pressed while it waited on NTH-62."). The switch `start-press` is kept: W-J1 stays `merged` until the Template Developer's word. Claims, not built: the other W-H15 presses need the same pointer from the tab the ticket left (W-J5, as ruled); after a started ticket's blocker closes and no run picks it up, the "where it is" line still says "as it should be"; the no-note sentence shows twice on the Planning tab (head and block); Start tickets being off the release page has no test; the chat and the status page draw a list kept while the switch was on until the next read. Harness, for a later small change: `counts` does not name the ticket a read was for; the browser helper's `ticket("NTH-4")` matches NTH-418; there is no second presser among the try users.

### The board rebuild (W-J1 to W-J7), planned — 2026-12-10

From the specification at `cf645d9` (§"The board": six lanes, Start is a press, a card names its phase, links both ways). Planned, not started; W-H7's refactor pass keeps priority. Item files were drafted by the Orchestrator at the Template Developer's word, from the specification at `794312b` and its answers of 2026-12-10 (the board's facts read on the live board that day); it reviews them.

- **Switches.** W-J1 has its own, `start-press`, because it is on today's page and gates a framework change (agents cut tickets with `fdr_start` only after its install). W-J4 to W-J7 share one, `lanes`: off, the page and the service's reads of the board are exactly as today. W-J2 and W-J3 are `flag: none` (a store change with no behaviour, and the harness).
- **Order.** W-J1 and W-J3 start together. W-J2 follows W-J1 (Start adds a press; the column replaces the four stored sentence endings of W-H15 and W-H16, and Start's, in one move). W-J4 after W-J3, so its reads are tried against a stand-in that has such tickets. W-J5 is the large one and waits for the narrow drawings only for its narrow layouts. W-J6 and W-J7 can overlap W-J5's refactor pass.
- **Cost, to be measured in W-J4 before W-J5 is built:** today one refresh of a project is about five list calls and one read per waiting ticket (about 306 board calls an hour with 3 tickets while a page is open). The lanes add the open tickets with no label and the goals: two list calls a refresh if a list row carries assignee, status, blocked-by and goal, about 120 an hour more; one read per such ticket if it does not, which would not be acceptable and goes back to the Template Developer.
- **W-H7 and the lanes.** The self-refresh script draws sections in place and guards them by focus; W-J5 replaces sections with cards. W-J5 carries the in-place draw for cards, behind both switches, and its QA tries `lanes` with `self-refresh` on and off.
- **For W-J5's wording, from QA of W-H7 and W-J1 (Template Developer, 2026-12-10; none a fault):** a pending press's line "Where it is now is being read." stays after sign-out; after a held press settles with `self-refresh` on, the block carries a second sentence beside the first; the foot bar says "while you are in it" when a section is held only by typed text. Claim for W-J5: the one-day take-back sentence is page-level and shows on every tab; the block of returned notes stays where it is, with a pointer from the tab the ticket left.
- **In this rebuild from earlier notes:** the "Finish this press" question (W-J5, needs a ruling), the code column (W-J2), the three try-harness gaps (W-J3).

### W-H7 re-try and fix-forward 4 — 2026-12-08

A real-browser QA re-try on main at `cb55adf` (try harness, switch off then on) found every acceptance criterion passing except three: a held press that settles after the page's held watch has run out (about 295 s) was never drawn though the page kept polling; closing an opener did not release a held-back section while focus stayed on its summary; a hidden tab said it "is asking again" while asking nothing. The finding as first recorded (a held press never shown settled) was gone. Rulings by the Template Developer: with the switch on the poll's own fetch draws a settled held press; closing an opener releases its section; hidden, the page says it has stopped looking. Fixed forward on `w-h7/fix-4`, behind `self-refresh`; this round does not count against the earlier cap. The switch stays until the user has seen it on the real page.

Fix-forward 5 (QA on fix-forward 4 failed on two points): the held-back and said lines moved to a bar fixed at the foot of the window, so what he is focused on does not move when they come and go; with the switch on a hidden tab asks nothing, the held watch included, and its line says so; the template's reload sentence is hidden while the page polls (one voice per state). Left: releasing a marked section with the page at the very top still moves the summary by the section's own mark (142 px); the heard line wraps to two lines while hidden (22 px); the Archive's short retries are not paused while hidden.

Refactor and security pass (2026-12-10, QA'd twice on its branch in a real browser): the foot bar says its sentence once with one button and the page's scroll padding follows its height (0 Tab stops covered at 300, 360, 420, 1200 and in the overlay); a held section is marked by an outline, with no line in it, so marking and releasing move nothing; a hidden tab asks nothing, the Archive's retries included; focus on a closed summary releases a section that left and an Archive item, and focus is handed to the next ticket's title; a ticket that moved tabs while he was in it moves when he leaves. Signed out, every watch of the page stops at its first answer that is the sign-in page, with the switch on AND off: the live page had gone on asking (up to 30 asks per held press) after sign-out. Three protections whose tests passed with the protection removed are pinned (a signed-out poll cannot queue a board read). The JS suite's stand-in DOM no longer prints without end on a failed element assertion (the cause of the runaway test run of 2026-12-10). The switch `self-refresh` is kept by ruling: W-H7 stays `merged` until the Template Developer's word after the user has seen it.

Known after the fix, for the refactor pass: the line "keeps looking for changes" also shows on a held press while the tab is hidden; a section that left or moved tabs, and an Archive item, are still held by focus on a closed summary.

Later item, small (try harness gaps QA named): the press POST cannot be delayed past 30 s; `ticket … "round":"none"` leaves the labels on (`"closed"` makes a ticket leave); no real hidden tab or screen reader. The shared test venv under `/tmp` can be emptied by a cleanup: rebuild it from `qa_service/requirements.txt`.

### W-H16 — 2026-12-05
Follow-on of W-H15, the press path, `flag: none`. Built by opus (PR 46, `9608369`): a press found by a read with the ticket in hand standing as the press sets it, without its comment, is recorded done with that remark kept; it has its pressed section and "where it is" line; its notes are still unsent drafts and nothing calls them sent; a generic record is upgraded by reads already made, never the other way (the owner's ruling); no new board call, no schema change. QA passed on main in a real browser. Refactor pass (the security review; 57 mutants, thread races, forged posts: no draft lost, duplicated or called sent in any ordering): 12 found, 4 acted on, 8 declined; QA passed its branch.
1. Fixed: the remark says how the ticket stood when it was read ("it was handed on and in progress when it was read"), so it stays true after the ticket moves on.
2. Fixed: where the ticket waits again, an earlier stay's press is not said as the present state; only the presser still keeping a note that went with it is told, of "an earlier press".
3. Fixed (security): six protections whose tests passed with the protection removed; the stored sentence endings the rule keys on are pinned by tests.
Accepted and left: a person with a board login who puts the ticket in the state the press would have set makes the page say the press itself landed (the owner's ruled evidence; QA complete is the weakest case, as it adds no label); no note is lost or called sent.
For the redesign, a second recorded question beside "Finish this press": behaviour keys on four stored sentence endings on the press record (two from W-H15, two from W-H16); a small code column with a one-time carry-over would replace them. Not now; if a third item needs to key on a stored sentence, it goes to the item's owner before it is built.
Follow-on, counted against W-H15: its generic sentence ("…which has left the round") is still shown on a ticket that is back in the round; it gets the same earlier-press treatment by a fix-forward PR.

### W-H15 — 2026-12-05
A person's note could be lost while the page said it was sent; ⚠️ the press path, `flag: none`. Seen once by a QA pass in the try harness's `held-closed` scenario; the builder (opus) reproduced it first through the product's own paths (a press whose update was lost, the ticket then moved by another hand, was settled as done by a read and its draft deleted with nothing on the board; five paths) and fixed it (PR 43, `ae9b345`). No test had caught it because the stand-in board's lost answer never put the comment on the ticket, and tests stood for "the board did it" by removing the label alone. The item's owner then read the real board's code: for the service's kind of caller one press is two writes, the update first and the comment second, so the real partial state is the update applied without its comment. QA passed the item on main; the refactor pass (the security review) acted on that board fact and took two further rounds after QA failed its branch twice on the late-landing case in the Archive block; the third real-browser QA passed.
As it stands: the label gone counts as landed only when the press's own comment is on the ticket; otherwise, after a read made two minutes or more after the service stopped waiting, the page says the press's comment did not reach the ticket (and that the press itself landed when the ticket stands as the press sets it), the notes are unsent drafts again and nothing is posted; a note counts as sent only when its words are in the press's comment; every send from such a ticket looks for the press's comment first; a "did not reach" statement is taken back in words, for a day, when the comment turns up. The stand-in board's lost answer names what reached the board ("update without its comment", "comment and label"); a comment without its update is refused.
Fixed by the refactor pass beyond the board fact (security): a returned draft the person had edited was deleted when the old comment landed late; a person with a board login could write a comment signed as the press and make the service say a note was sent; a held section that vanished mid-request answered 500.
Accepted and left: a comment forged by a person with a board login still makes the press itself count as landed, never its notes (everyone with a board login is a member of the team; the id rule stays); a returned note in an Archive block can be sent or deleted, not edited in place (no layout change before the redesign); a row with no id to look for settles done as before with its notes held as "may already have been sent"; a ticket with more than 100 comments newer than the press is judged not reached.
For the redesign, a recorded question, no code changed: "Finish this press" (W-H4) and the state "its comment is on the ticket, the label not yet changed" are reached in the tests by a slow board that writes the comment first, which the real board does not do. The one real sequence that gives it is another hand putting the label back after the press landed, and there Finish would undo that hand's change. If the redesign keeps a Finish, it is to be designed against the board's real order.
Follow-on: W-H16 (a press the service knows landed stands as done).
Fix-forward 1 (2026-12-05, ruled by the item's owner; PR 48, `7cee929`, and its refactor pass): where a ticket waits again, the generic "did not reach …, which has left the round" was shown as the present state. Now nothing is said of an earlier stay's press, except to the presser still keeping a note from it, in the past tense. The refactor pass found the take-back lost for any press of an earlier stay (the draft vanished without a word when its comment turned up) and fixed it ("The comment of an earlier press of X (Accept) reached the ticket after all…"); it also made the harness's late landing apply an update once, as the real board does. QA passed on main and on the refactor branch in a real browser.
Known limit, accepted by the item's owner, not built against: the kept note can be on the ticket twice when a new press in the new stay carries it and the old press's comment arrives only after that. It needs the board to write a comment later than a ticket takes to leave the round, return and be pressed again; the service looks for the old comment before sending and it is not there yet. If it is ever seen on the real board, it goes back to the item's owner.

### W-H13 — 2026-12-05
The try harness, `flag: none`, tooling. Why: five QA passes on 2026-12-04 took 25 minutes to 3 hours, most of it writing their own start scripts, proxy and data. Built by opus (PR 37, `db01672`); the first passes to use it spent 45 of 65 minutes on what it lacked and its own QA failed narrowly, so fix-1 (PR 40, `b8721c8`) added every outside source through its real reader, refused writes, named scenarios and a fresh browser profile per open; a ten-item QA pass then took 9 minutes, about 60% of it checking. Fix-2 (PR 41, `1343adf`) added what the item's owner approved: an earlier commit's store reopened by the current code, a stand-in model that fails as the SDK does. Refactor pass (the security review): 21 found, 10 acted on, 11 declined; QA on its branch found the `kept` recipe wrong, fixed there.
1. Fixed (security): `stop` could end another run whose directory began with the same text; it now wants a process started with exactly this directory.
2. Fixed (security): the control's clock took NaN and infinity; a non-ASCII token header dropped the connection; a pid file holding no process id gave a traceback.
3. Fixed (security): `PagePeriods` accepted 1 ms; the floor is 100 ms, from the harness too.
4. Fixed: tests that left processes when a refusal failed; two assertions that raced a read behind a page; the harness tests take about 20 s.
Checked and clean: the product is untouched without the harness (`page_periods` is set only by the harness's services; nothing in `qa/` imports `tools/`; the image copies only `qa/` and `bin/`).
The one product touch: `Services.page_periods` and `data-qa-watch`, harness-only.
Still lacking, for whoever next needs it: a release in the standard data and a git stand-in that answers the release reads; a documented way to make a press's comment land late; `old`/`upgrade` rebuild the standard data, so a settled press cannot be compared across an upgrade.

### W-H14 — 2026-12-05
The rule W-H12 made for the board, at every door, `flag: none`. Built by opus (PR 38, `f1faa83`): one `wellformed.well_formed` for every outside reader, `usable_id`, and `whole_number` for every number from a form or an address (a criterion added while it was building, after the `isdigit()` then `int()` fault had turned up in three handlers). The builder found one fault the earlier review had not reached: a flag name with a lone surrogate in an app's status broke `/`. QA passed (every source, no findings). Refactor pass (the security review; 46 then 57 mutations, 40,000 fuzzed requests, stores written by the previous commit's code reopened): 13 found, 5 acted on, 8 declined, plus two additions ruled by the item's owner:
1. Fixed (security): a pull request list kept before the item still answered 500 while the git host failed.
2. Fixed (security): the sign-in form cookie's number had no length cap (5,000 digits gave 500 before any sign-in).
3. Fixed (security): a chat conversation holding a lone half failed every later send.
4. Ruled and added: every kept body read back from the store goes through `wellformed.as_kept`; one the cleaning would change is treated as not kept and read again. A posted app status is cleaned, not dropped (nothing to ask again).
5. Ruled and added: a harness post or a status post whose bytes are not UTF-8 is refused 400 naming the field.
Two W-H3 tests were removed: they drew a project id holding a lone half through the stand-in board, which can no longer be kept. QA passed the branch with the try harness in 24 minutes.
Left: a dropped pull request says nothing (no markup before the redesign); `release_facts` could not be tried meaningfully with the harness (its git stand-in answers 404 for the release reads).

### W-H11 — 2026-12-04
`merged`, behind the `archive` switch (off as shipped); the switch stays until the installer has seen it on the real board, then it is removed and the item is done. Built by opus (PR 31, `3bceb98`), which also removed W-H9. Real-browser QA failed once (a held note's block not redrawn after Send again; two minor), one fix-forward (PR 34, `bd00cff`), second browser QA passed. Refactor pass (the security review; 35 mutations, 406 forged GETs, hostile lists and rundowns): 16 found, 7 acted on, 9 declined; QA passed its branch in a real browser.
1. Fixed (security): a note that rode an unanswered Accept could be posted a second time from the Archive.
2. Fixed (security): a failed rundown read was retried on every open by any signed-in user; now once a minute, and the opener says why.
3. Fixed (security): a forged `count` gave HTTP 500 (now W-H14's number rule).
4. Fixed: tests for the rundown's redaction and cut; four tests that passed with their protection out.
5. Added on the owner's ruling: the kept list is cut at 200 after sorting when the board sends more.
Declined and left: a draft written in the Archive can still be sent after the switch is turned off mid-use (accepted by the owner). Not known without the real board: whether a comment reopens a closed ticket; whether more than 100 closed rows come back.

### W-H12 — 2026-12-04
Two faults found by W-H10's refactor pass, `flag: none`. Built by opus (PR 32, `1dd40e5`); QA passed the wait sentence and confirmed a third fault of the same class (a lone surrogate in a title gave HTTP 500), so the item's owner widened criterion 3 and one fix-forward landed (PR 33, `880b2a9`): every board answer made well-formed in `board_http`, a bad row dropped and said once. QA passed it through the real `HttpBoard` in a real browser. Refactor pass (the security review; 32 mutations, 60,000 fuzzed answers, worst 0.37 s on a 4 MB answer): 15 found, 4 acted on, 11 declined.
1. Fixed (security): a refused write's own words bypassed the cleaning and made the press answer HTTP 500.
2. Fixed: three test gaps (a lone low surrogate, the catch for a body nested too deep to walk, planning's "at least").
Claims, ruled on by the item's owner: the git host, harness post and other outside readers need the same boundary, and an id that trimming changes or that is `.` or `..` is dropped (both W-H14); the status page's accepted list may drop a bad row silently (left so).
Seen by QA and left: a press the board answers with HTTP 5xx is held as "has not landed yet" (W-H4's rule), not "Nothing was sent"; a planning ticket with a future `updatedAt` read "at least 4 minutes" on a forwarded test clock where the QA rows read "less than a minute" (not established).

### W-H10 — 2026-12-04
Built by opus (PR 30, `49110aa`), `flag: none`; QA passed on main; one refactor pass, which was the item's security review (about 60 of its 75 minutes attacking the running code), then QA on its branch in a real browser (pass), then its PR. Found 14, acted on 5, declined 6, claimed 3:
1. Fixed (security): the form's `stay` value raised HTTP 500 on odd digits and read foreign digits as the number; it is now compared as text.
2. Fixed (security, older than the item): a page drawn in one stay could press the ticket's next stay when the ticket left and returned with no press in between; the field now carries the stay's start.
3. Fixed (security): a press whose label the board took off late kept its stay open when it was the only ticket under that label.
4. Fixed (security): "within the hour" was not a bound when one QA list was emptied by another hand; the label ids are asked once an hour while any list is empty (one labels call an hour in that state).
5. Fixed: 13 of 34 mutations survived the item's tests (3 equivalent); tests added for the rest.
Declined, with reasons, in the PR. Claims: the carry-over of a slow-board press at upgrade (ruled out for the first install by a read of the live store; the check is in the README under "A store from before W-H10 is carried over"); the understated wait and a malformed id from the board (both became W-H12).
Its branch took three merges of main (W-H11, W-H12 and their fixes) by its own agent, which twice caught breaks the text merge hid.

### W-H9 — 2026-12-04
Superseded by W-H11 before its refactor pass; its code is removed there. Built by opus and merged behind the `rundowns` switch (PR 29, `4eea583`), off as shipped and never switched on anywhere; its QA pass was stopped when the user chose an Archive sub-tab instead ("a better thing to do with accepted tickets is to slip them into an archive subtab"). No refactor pass was run.

### W-H5 — 2026-12-04
**Done.** The installer gave the word after a real answer on the live service with a real key ("chat works great", the user): the `board-chat` switch is removed (a project with a chat key has the chat, one without does not), QA on the removal branch passed, and the README lists the key's header, the key try and a real streamed answer as proven. What follows is the item's history.
FWADR-049 cycle. Executor: opus. Merged on its self-test and the gate (PR 20, `cf31d6d`), behind the `board-chat` switch, off as shipped. Practical QA on main with stand-ins for the model and the board: pass, all eleven criteria with evidence, no retry. Refactor pass (claude-fable-5-2): 14 findings, 4 acted on, 9 declined, 1 claim; the item's tests 85 → 71; QA on the refactor branch: pass.
**Status stays `merged`: only the switch's removal is outstanding, and it waits for the installer's word** after the first real answer from Anthropic on the server (the Template Developer's decision). What the removal takes out is listed in the refactor PR's description.
The claim, settled by the Template Developer as wording: a named ticket's material also carries its title and the newest comment's author kind and time; the item and the spec now say so. The settings page's sentence and the panel's note are to say it too (carried in W-H7's PR).
Proven on the server by the Template Developer: the image builds with the SDK's pins; a real key passes the key try. Not yet proven: a real streamed answer; the front door passing chunks as they come; the panel in a real browser and with a screen reader.
Declined by the refactor pass and left: a model that goes silent after the browser has left holds its slot and worker until its next piece or the 60 s limit; an answer whose browser went away records no tokens; a key try answered with 400, 404, 429 or 5xx says "Anthropic did not answer".
Dependencies: `anthropic==2.17.0` and its closure, 19 pins; the install floor is Python 3.11.

### W-H4 — 2026-12-04
Ran the earlier cycle. Executors: sonnet for the build and first retry, opus for the second. Reviewer: `fix` twice, then `ship` (retries 2 of 2). QA: three passes, the last a pass.
What holds: a press's time is 30 s and its one update gets all that is left; a held press is never resent and settles by a read of its one ticket (the poll, the board step, a page open within one 2 s budget); landed is the label gone or the press's own comment, known by an id that was not there when the press began; the button comes back two minutes after the give-up when neither shows; ten minutes after the comment is first seen with the label still on, Finish this press sends labels, assignee and status without the comment; notes that rode in a held press are shown as sent and cannot be changed until it settles; eight server threads, two sign-in hashes at once; a duration from kept data is measured to when it was read. Folded in: the page budget is 1,000,000 characters.
Carried, none blocking:
1. Once the comment is seen the section is no longer pending, so the page stops asking and can say the label change is not applied after it is; after a late landing the first reload still offers the press and calls the note unsent (pressing is safe). Both end with W-H7's self-refresh.
2. A note typed in a held section's box while it settles uses up the once-only result sentence unseen; the same when the page opens on another tab.
3. "Note saved … and so does a press" is said during a hold, when no press is offered.
4. With several presses held and the board down, each page open costs about 2 s.
5. A board user's copy of the press's comment made during the hold counts as the press's; more than 100 newer comments hide the press's comment; Notify more than an hour after a give-back can post the note again.
6. Four rules pass the suite when removed: the stay check inside `finish_state`, the widened `touch_read` guard, `_told_on_open` limited to held presses, `rest_at` never moved once set.
7. Not seen in a real browser: focus, the poll, the Finish button.

### W-H6 — 2026-12-04
Ran the earlier cycle. Executor: sonnet. Reviewer: `fix` twice, then `ship` (retries 2 of 2). QA: one pass on the first build.
The renderer is the service's own (`qa/markdown.py`); no new dependency. Decided by the Template Developer during the item: https and board links only; no folding by length; a single newline is a line break; the one-line summary is plain text; notes are drawn as comments; the page's content-security policy tightened (`default-src 'none'`, the service's own script, images, forms and connections only, inline style allowed, style attributes not); `/settings` never framable.
Bounds: 100,000 characters a text; 1,000,000 a page, the shown tab first (about 2.3 s of drawing at the very worst).
Carried, none blocking:
1. Not seen in a real browser, nor the bubble on a real dev origin, under the new policy.
2. "Goes to" does not see a host written with a dot look-alike that NFKC does not fold, a single-label host with no scheme, or unusual IP spellings.
3. `(ACM-1 and ACM-2)` links neither identifier.
4. Hostile texts in the shown tab can still turn later texts in that tab plain.
5. The timing tests are slow on a loaded machine.
6. A lone surrogate from the board still gives a 500 in places (older than this item).

### W-H8 — 2026-12-04
First item of the FWADR-049 cycle. Executor: opus. Merged on its self-test and the gate (PR 17, `3c7bb6c`). Practical QA on main at that commit: pass, all six criteria with evidence, no retry. Refactor pass (claude-fable-5-2): 6 findings, 1 acted on (a test for the store that cannot be written), 5 declined; the item's tests 17 → 11; no product code changed; QA on the refactor branch: pass.
For later builders: add `Switch(name, sentence, item, date)` to `SWITCHES` in `qa/switches.py`; ask `switches.is_on(project, name)`; tests use `tests/switch_help.py`.
Carried: `scripts/check-touches.sh` could not parse `w-h8.md` (unquoted `purpose:` values holding a colon and quotes), so scope was judged by hand: only `qa_service/` and this file. Declined by the refactor pass and left: opening a store with an older release drops newer switches' stored state (the result is off).

### W-H3 — 2026-12-03
Executor: sonnet. Reviewer: `fix` twice, then `ship` (retries 2 of 2). No QA pass (size S, no marker).
Folded in on the Template Developer's word: a press that carried notes says so ("Sent, with your note." / "Sent, with your N notes."), replacing "N note of yours went with it."
The tab is `/?tab=<id>` (`p-<project id>`, `planning`, `unknown`); every tab's panel is in the page and the script switches without a request; a tab's count is the tickets waiting, a pressed one that has left the lists keeps its section and is not counted.
Carried, none blocking:
1. A signed-out link to `/?tab=x` loses the tab at sign-in (sign-in has no return address).
2. Run it again after a tab click was checked in two halves (script sets the field; server follows it), not in a browser.
3. A board project NAME holding a lone surrogate still fails when a press stores it (older than this item); an id is handled.
4. The status lines above the tabs are not per tab; the Back button does not step through tabs.

### Fix: wanted labels are asked again — 2026-12-03
The kept map of label ids was asked for again only when a waiting label was missing, so a board where `fdr_question` was made after the first read never showed its planning tickets. Now any wanted label missing from the kept map (the waiting labels, `lead_review`, `fdr_question`, listed once as `WANTED_LABELS`) is a reason to ask the board again once the map is `LABELS_RECHECK_S` old, at most one extra call per period, also on a board that truly lacks the label. When the kept ids still find the waiting tickets, a complete answer (every waiting label) replaces them, so a deleted label is forgotten, and an incomplete one is merged into them (a label it carries is updated or added, one it lacks keeps its kept id), and a failed or incomplete answer does not fail the read: the list is read with the kept ids and the ask counts as made (next try one period later, kept in `labels_at`). A kept list written by an older version is asked again on its first read. The separate `lead_review` ask and `lead_asked_at` are gone; an old list carrying the field still loads. Executor: sonnet. Reviewer: `fix` three times, then `ship`; retries 3 of 2, the third on the user's word ("Option A"). Carried: with tickets waiting and every wanted name present the map is never asked again, so a label recreated under a new id is not picked up (older than this fix); one failed ask delays finding a new label by a period.

### W-H2 — 2026-12-03
Executor: sonnet. Reviewer: `fix` (eight defects), then `ship` after one retry (1 of 2). No QA pass (size S, no marker).
Folded in on the Template Developer's word: the note a refused post shows (403: signed out or form out of date, nothing was sent, the typed text stays), the gate's log line naming the reason, the test of the view's Release link, the README's "Without Docker" names.
Carried, none blocking:
1. A post over 64 KB (413) is refused before anything is done, yet the note says it "may have gone through".
2. The server's own 500 page says "Nothing was changed by this request", untrue of a notify that failed after the board answered; the script's note is what is shown in place.
3. Ticket branch reads are one board call per waiting or planning ticket per ten minutes, with no cap on the count.
4. On a first open with no list kept, the links appear two opens later.
5. Only the newest 500 pull requests of a repo are read; an older one shows as none.
6. One bad row from the git host fails the whole read; the only sign on the page is the list's growing age.
7. A branch name that redaction changes never matches by equality, only by the identifier rule.
8. A git project changed by editing the registration file by hand keeps the old list until the next good read.
9. Not proven on a real host: the merge-request read and the board's `currentExecutionWorkspace.branchName`.

### W-H1 — 2026-12-03
Executor: sonnet. Reviewer: `ship`, no defect, no retry (0 of 3). QA over real HTTP on localhost: no defect.
Carried, none blocking:
1. A signed-out user who follows `Rel` lands on the view after sign-in, not on `/release`; there is no return address on sign-in.
2. The view's Release link opens in the top window, but no test fails when `target="_top"` is removed from `view.html`.
3. The view and the release press now share one origin and one form token, as decision 9 has it: the view's escaping and `script-src 'self'` protect releases too.
4. A branch in `qa/wsgi.py` `_dispatch_api` that compares the host with `qa_host` can no longer be true.
5. README "Without Docker" does not name the four `QA_*` variables (`QA_LISTEN` among them) or say that the session cookie is `Secure` whatever the scheme.
6. Sessions whose host is not the project's `qa_host` are deleted each time the registry loads.
7. `scripts/check-touches.sh` matches exact paths and cannot pass for a `touches:` entry that is a directory.

### W-G1 — 2026-12-03
Claimed by Orchestrator. Also took the concerns carried from W-E1 and W-F1 and the "not known" rule for a pressed ticket, so it touched `qa_service/qa/` as well as the tests. Reviewer: ship-with-concerns after one retry (a host's text was cut before it was redacted, leaving a piece of a secret). The Reviewer planted five cross-project faults in scratch copies; the two-project suite caught all five. No QA pass (tier S, no marker), though release code changed: it was reviewed twice by probe at the W-F1 bar. Open after the last item, none blocking:
1. The README does not say that a secret shorter than 8 characters is not used for redaction (`redact.MIN_SECRET`).
2. The board's successful answer to a press is stored cut and not redacted (`qa/handlers/presses.py`); no page draws it.
3. A host that breaks an echoed secret across lines leaves fragments redaction cannot know.
4. "Fewer than 200 runs back means the whole history" is unconfirmed on a real board.
5. Creating a tag has never been made against a real git host by this service.
6. The no-project-knowledge search checks the README only for fixture names, because its history sections name the project the view was carried over from: the Template Developer's decision.
7. The W-item's `touches` named only `qa_service/tests/`; the scope was widened by message.

### W-F1 — 2026-12-03
Claimed by Orchestrator. Reviewer: ship-with-concerns after one retry (a failed read of `main`'s head let a press through unasked; a held tab had no way out). QA: pass, 16 of 16, driving the release pages against a GitLab-shaped fake behind the real git client. **Creating a tag (`POST repository/tags`) has never been made against a real git host by this service: the first release from dev is its first proof.** Rules fixed here, for the Template Developer to adopt or change: "the next version" is exactly the next patch, minor or major after the highest tag of the tab's form; an app with no dev status address is released from its posted status, and a post older than 24 hours asks for confirmation; "must release before" is not built. Concerns carried to W-G1:
1. A 4xx on the create followed by a failed tag read is recorded "nothing was made", though the tag may exist; record `unconfirmed` so the recheck can settle it.
2. A tag that appears after a release was given up deploys unfollowed; let a tag read at the approved commit move a given-up row to `tagged`, and say so in the README.
3. A raise during a press's reads leaves an `approved` row showing "in flight" until the next press or presser open; mark it refused at once.
4. The settings guard reads the in-flight rows before the change is applied, and `git_project` and `git_api_url` can still change under a release in flight.
5. A git host's refusal words are redacted of the press's release token and the read tokens only, not of the project's other secrets.
6. After a failed release on a commit dev still runs, the tab offers a button that is always refused ("already released as…") with no hint to retry the pipeline; the held-tab sentence says "held until the tag shows" and omits the recheck; the confirm button says the version while the sentence says the tag name; the comment keeps the old name when the version is changed.
7. The one-write test misses an aliased or `getattr` call; README step 4 says the head is read only when the tab names `dev_behind_main` (it is always read); tests-first was not kept on four slices of the first cycle.

### W-E1 — 2026-12-03
Claimed by Orchestrator. Reviewer: ship-with-concerns after one retry (the README's first-install order did not work as written). The image was built and run from the README by the Executor and twice by the Reviewer. No QA (tier S). Concerns carried to W-G1:
1. README "Running it" says the service refuses a file made or replaced by root; true only of a secrets file. A root-owned registration still loads.
2. Register step 1 leaves a filled-in `secrets.json` in the checkout root, world-readable under the usual umask until step 2 removes it; add `umask 077` or a `chmod 600` after the copy.
3. `qa/fakes/` ships in the image, being inside the package.
4. From the Template Developer (specification §"The board", "After a press"): when the board's newest 200 runs do not reach back to the press and none is for the ticket, where the ticket is reads "not known", never "nobody is working on it".

### W-B3 — 2026-12-03
Claimed by Orchestrator; dispatched beside W-D1 and merged after it. Reviewer: ship-with-concerns after two retries (a note typed with a refused press could still be dropped; then a Notify could reach a ticket the view never showed). No QA (tier M). Rule added on review: the service never writes to a ticket it has not read from this project's board and found to be this project's. Also in this item: the ten concerns carried from W-B2 and W-B5, the footer by the agents stamped last, two sentences for a refused git-token try, the runs read cut to the newest 200. Concerns carried to W-E1 or the next item that touches the view:
1. On a busy board a ticket whose queued or running run is older than the newest 200 runs reads "Nobody is working on this ticket" after five minutes: a false alarm. Stated in the README.
2. Without script, the 51st unconfirmed draft is not saved and the page then says the text is still in the box, which is false after the reload. The bound is checked only on the first draft for an unlisted ticket.
3. Hand-made posts with an unknown `kind` or `do`, or a round outside the three, still drop a typed note; no page form sends them.
For the Template Developer: a refused board-key try gives five sentences (the three one-company reasons are kept), not the two of the added line; the per-ticket `board.issue` read for a pressed ticket that left the lists is not in the specification's "What the view asks the board"; a 500 answered to a press is held and re-read, not called a refusal.

### W-D1 — 2026-12-03
Claimed by Orchestrator; dispatched beside W-B3 and merged before it. Reviewer: ship-with-concerns after one retry (a huge integer `seconds` was a 500). No QA (tier M). One addition to the specification's post format, for the Template Developer to adopt or change: an optional `"app"`, required when a project has several apps. Concerns carried to W-E1 or the next item that touches the harness:
1. Pruning exempts only the commit known at post time: with the dev status unknown when runs arrive, or a deploy landing after more than 200 later posts, the view says "no result" until the harness runs again. Never a wrong result. One README sentence.
2. "Ran N ago" trusts the build's `started`; say when the run arrived instead, or beside it.
3. `times.parse_time` is shared, so its stricter rules (no impossible dates or offsets) now apply to board timestamps too; none seen that it would refuse.
4. One slice (the webhook interface and `/harness/again`) was committed before its tests; the tests prove it.

### W-B5 — 2026-12-03
Claimed by Orchestrator; dispatched beside W-B2 and merged after it. Reviewer: ship-with-concerns after two retries (a deeply nested `look` broke every later change; the lock-out recovery text was wrong; a stored secret could be sent to an address a presser typed; a percent-encoded host passed the public-name rule). QA: pass, 16 of 16, with real files. Rule added on review and now in the specification: a stored secret is never sent to an address its holder did not type it for. Concerns carried to W-B3:
1. The links form has three slots and no remove button; a release button is removed by clearing its fields.
2. A removed user's drafts stay in the store and would reappear if the same username were added again; drop them on removal.
3. A refresh queued before a key or board-address change runs once more with the old pair, and its settle step could settle a press from that read; bounded by the 30-second budget.
4. `https://[v1.x]/` (a bracketed host) is accepted as the name `v1.x`; refuse `[` in the authority.
For the Template Developer: names under `.localhost` are refused (a service run against local dev slots could not register a status address); the board and git tries still tell unreachable from timed out from an HTTP code; the 16,000-character bound on `releases` may be tight for W-F1; the item that first sends anything to `harness_webhook` must apply the destination rule.

### W-B2 — 2026-12-03
Claimed by Orchestrator. Reviewer: ship-with-concerns after two retries (with script on, a press did nothing and a saved note was lost; double submits; a lost answer treated as a refusal; then four paths in the press states). QA: pass, 15 of 15, driving the pages against the fake board. Stated limits, in the README, and concerns carried to W-B3:
1. A slow refresh can take back the record of a press that landed (the list was read before a late write arrived). The board is not written again; the press has no record. Note when the read began and settle "did not land" only when that is 30 s after the press.
2. With a null `blockedTransitionAt`, a done press is superseded on any agent comment after it. If a board accepted the update but kept the label, a deliberate second press sends a second update. Rests on the one-call update; confirm on each target board before first use.
3. A 500 after a partial write is filed as a refusal: "Nothing was sent", though the update landed. No second write.
4. A note typed with a press that is then refused as stale is saved as a draft on a round already pressed: it can be deleted, never sent, and nothing says why.
5. A label or agent removed from the board after the service read it is not refused by the service; the kept id is sent.
6. During the 30 s hold the section has no note box; the hold counts from the request's start; the held sentence repeats itself; a stray space in "Look at <ticket> .".
7. No test drives a real `HttpBoard` through a handler for the gateway statuses.

### W-B4 — 2026-12-03
Claimed by Orchestrator. Reviewer: ship-with-concerns, one fix cycle (accepted rows were trusted without a check; one app's raised ask dropped every app's status), main merged in after W-C1. Concerns carried to W-B2:
1. No test asserts that links leaving the QA host from framed `/status` carry a target; run the framed-link check on `/status?frame=1` too.
2. With no `lead_review` label on the board, every status-page refresh asks for the labels again; the README says hourly.
3. If the project-names read fails, tickets of a board project not yet known are dropped silently; keep that as a problem on the accepted list.
4. `read_first` does not drain the step queue when it ends.
5. A duplicate `urlsplit` import in `qa/registry.py`.
6. `?status=done` on the board's issue list is unverified against a real board and unpaged (Template Developer to confirm); a wrong filter is harmless since each row is checked.

### W-C1 — 2026-12-03
Claimed by Orchestrator; dispatched beside W-B4 and merged before it. Reviewer: ship-with-concerns after one retry (the bubble's style element was blocked by a strict host `style-src`; a machine path in a test). **The panel's behaviour in a browser has no automated test;** the first real check is on dev. Concerns carried to W-B2:
1. The home-path test walks untracked files under `qa_service/` and misses `/home/`; walk `git ls-files`.
2. `bubble.js` is at 77% of its 12 KiB ceiling; the Release Manager button will add to it.
3. `view.js` focuses the first visible input on every framed page; limit it to the sign-in form before notes add fields.
4. To check in a browser: focus after `qa:ready` with the sign-in field; a strict `style-src` host; Escape from both sides; phone width.
5. `aria-modal` with the bubble outside the dialog; the two floating circles cover scrolled content.
6. A `dev_origins` page can frame the view and overlay it: W-B2 decides whether a press inside the frame is accepted.

### W-B1 — 2026-12-03
Claimed by Orchestrator.
Reviewer: ship-with-concerns, no retry. Concerns carried to W-B4, which touches the same code:
1. No test declares a tier; say in the README that `qa_service/tests/` is Tier 1.
2. `text._without_the_punctuation` is quadratic on an address followed by a long run of `)`: 4.5 s a render at 80,000. Count once or cap the run.
3. `UrllibTransport.get` can raise `ValueError` or `UnicodeEncodeError` into a page (a key with a newline, a malformed host); build the request inside the `try` and answer a `TransportError`.
4. A kept list in an unknown format is a permanent 500 (`Ticket.from_dict(**data)`); treat an unreadable kept body as no list.
5. A cold open with the board down holds a server thread for up to 12 s; do not re-read within a few seconds of a failed try. If `behind(task)` raises, the lock is never released.
6. Assumed board shapes to confirm against a real board (Template Developer): `cli-auth/me` with `companyIds` and `isInstanceAdmin`; agents' `metadata.stamped_at`; the label list unpaginated.
7. `UrllibTransport.get` has no behavioural test (3xx as a reply, the size cap, a timeout, an HTTP error); test it through a stub opener.
8. Plain `http://` is accepted for the board and app addresses, so a key can travel in clear; refuse it at load.
9. Small: the size check in `board_http.py` re-encodes replaced characters; one extra labels call per refresh when nothing waits; the README's `AppSite` row is stale; `view.py` imports `registry` and `store` for types; the read deadline does not bound a slow-drip body; the no-git-host test only checks no module is loaded.

### W-A2 — 2026-12-03
Claimed by Orchestrator.
Reviewer: ship-with-concerns after one retry (a secrets-file value reached the log through a chained traceback; fixed). QA: pass. Concerns carried to W-B1, which touches the same code:
1. A flood of made-up usernames can evict an unlocked failure row, resetting a real user's partial count; never a lock (`qa/store.py`). Document or change.
2. `signin.parse_hash` defaults `min_n` to 2; make it a required argument.
3. An unknown username spends the first user's scrypt cost; spend the highest among the project's users.
4. Pass `threads=` to waitress explicitly (`qa/cli.py`); a sign-in uses about 128 MiB.
5. Log the message of a `ConfigError` at request time (its text quotes no value), so an operator sees which file to fix.
6. POST handlers other than `/signout` must require `request.user`, not `request.session`.
7. Leftovers: a dead `if False else` in `qa/registry.py`, a duplicate import and unused `Attempt` in `qa/signin.py`, unused `Store.lock_state`, one stale README sentence.
8. Signing in again leaves the previous session row until it expires.
For W-E1: the front door must rate-limit `POST /signin`; the README lacks a registration example, the required keys `dev_origins` and `pressers`, that the data and secrets directories must exist at mode 700, and how to install the pins.

### W-A1 — 2026-12-03
Claimed by Orchestrator; run as a spike by the Orchestrator itself. Result: `qa_service/README.md`.

### W-B3 — 2026-12-03
Released by the user ("yes include them"); the items are in `qa-view-build.md` section 3.
