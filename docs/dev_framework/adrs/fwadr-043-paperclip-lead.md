# FWADR-043: The Paperclip Lead reviews the whole board on a clock; budgets and a kill switch hold without it

**Status:** accepted
**Date:** 2026-11-19
**Deciders:** user (framework author) + Template Developer
**Evidence:** ThankMu's board, 2026-11-05 to 2026-11-19 — 137 runs, 48 tickets, about 950M tokens read

## Context

Every role on a Paperclip board looks at one ticket. Nothing looked at the board. In two
weeks on one project:

- One ticket ran 23 times, 9 of them failed, and nothing stopped it.
- A run polled a cancelled pipeline for 100 minutes, then died without closing its issue.
- Four tickets sat `in_progress` for ten days with no run.
- A ticket and everything split from it read 613M tokens; standalone tickets read 326M.
- One stuck process group (566 processes) held the agent host at its task limit for ten
  days. New runs died at start with `exit 255`, which read as unrelated flakiness.
- Every agent had been created with no budget.

The user's words: "an agent that runs every 4 hours and uses AI to look holistically at
the board, blocks and identifies outliers"; "there needs to be an insurance plan"; and, on
the name and the role, "it should be called 'paperclip lead' and its purpose according to
paperclip ethos is to hire subagents."

## Decision

1. **A meter and a reader, kept apart.** `scripts/board_meter.py` (framework-owned) reads
   Paperclip's records and flags tickets with reason codes. It costs no tokens and judges
   nothing. Its report changes nothing; its one acting mode, `--housekeep`, run every five
   minutes with no agent, only unsticks the queue (a run that died mid-ticket included: its
   holder is woken, at most twice in a row): it cancels a run that sat queued and never
   started, and wakes the assignee of that ticket or of one that never got a run. When
   the last four runs on the company all failed, on more than one agent, it wakes no
   ticket and says the host is at fault: on 2026-11-28 an agent host at its task limit
   failed every run for a night, and a wake there only starts one more run that dies.
   It then wakes only the Lead, every 30 minutes, as a probe; the Lead's first run that
   starts names what filled the host, and its success lets housekeeping restart the
   rest. The host is cleared by a script on a timer, not by an agent, because no agent
   can start on a full host; the user's order: detect, clear enough for a run, then
   wake the one that finishes the cleanup. On
   2026-11-20 one such queued run held the builder's only slot and two tickets sat for
   68 minutes with every agent idle; four hours is too long to wait for that, and
   nothing that has started is touched. The **Paperclip Lead** (`FW_Paperclip_Lead`,
   [`paperclip-lead.md`](../paperclip-lead.md)) reads the meter's output and uses
   judgement on what it flags, because a costly ticket can be the one that mattered.
2. **The Lead hires.** It may propose an agent for the board to approve. It is the one
   `FW_*` agent created with that permission. Its routine also keeps the company's
   package current: `status`, and on drift `sync`, unasked
   ([FWADR-040](fwadr-040-paperclip-mode.md) decision 4).
3. **Every four hours, around the clock.** A routine in the company package. A quiet board
   ends the run with nothing written.
4. **Waste is unuseful work, not cost.** The user: "If we're getting useful work, the cost
   of the run isn't as relevant. The thing that we're worried about is when we get
   unuseful work and we spend a lot of money and time doing it." The meter flags signs of
   unuseful work — repeated failures, waiting on something that has ended, orphaned and
   waiting tickets, split families — and shows cost as information.
5. **Work under way is never interrupted.** The user: "We have to make sure that actual
   coding is never interrupted." Per flagged ticket the Lead leaves, nudges or reports;
   one wake per run when nothing is live. `PAPERCLIP_LEAD_ACTS` is a project variable:
   `off` (the default) is report and nudge, and the log lists what it would have done;
   `on` lets it end a run that is **not working** (waiting on something that has ended,
   failing at start), block that ticket, and re-open a ticket it judges was stopped in
   error. It may ask a working run to "checkpoint and stop"; the agent ends its own run.
5a. **It settles an accepted ticket: the flag, then the post review.** The founder's Accept in his second QA round ([FWADR-045](fwadr-045-feature-flags-two-qa-rounds.md)) assigns the ticket to the Lead with `lead_review`
   ([FWADR-040](fwadr-040-paperclip-mode.md)); the assignment starts a run in which the
   Lead removes the ticket's flag in an MR of its own, the only code it changes (the
   user: "paperclip lead handles accept"), then reads what happened (the MR, the commit on dev, the harness, the run history),
   takes the relevant screenshots, and posts a rundown for the founder, then closes the
   ticket with `fdr_review_pending` in place of `lead_review`, which the founder clears
   once the rundown is read ("it can close the ticket.... note i can always reopen the
   ticket"). The user: "the purpose of the post review is for me to see a clean readable
   rundown of what happened on the run. KPIs are cost, confidence rating, items accepted
   and items rejected from the reviewer, ADR conflicts that need my approval to rewrite.
   Never in that list is the lead sending it back to the developer." The confidence is
   the Lead's own that the ticket is done; acceptance gets a light reading against the
   builder's evidence, not a re-test. Its rundown recommends, per Reviewer concern, a fix or not. **It never sends a ticket back on its own judgement:** a miss is a "Not
   met" line and the Strategist decides whether it becomes work. On THA-82 a send-back
   over two record corrections cost two hours and two cold starts after the code was
   live. A comment from the founder on a closed ticket that asks for a change is different: the Lead reassigns that ticket to its builder and does nothing else. It never reads the diff for quality. The hand-off is an assignment because Paperclip refuses an agent's
   `in_review` that nobody owns; the report then arrives minutes after the merge, at the
   cost of one Lead cold start per ticket. The steps are in
   their own short document ([`paperclip-post-review.md`](../paperclip-post-review.md)),
   fetched only in a run that has a ticket to review, so the board look keeps its budget.
6. **It answers to the health of the company, in the planning repo.** `docs/paperclip_lead/`
   holds `log.md` (one entry per run that did anything) and `triage/` (one file per issue
   for the human and the Strategist). It sets no labels for board health.
7. **A reading list of two, no bootstrap report.** Six runs a day cannot afford the usual
   list; the meter's output is the context.
8. **No budget ends a working run.** Budgets are soft project variables:
   `PAPERCLIP_AGENT_BUDGET_CENTS` per agent per month and `PAPERCLIP_TICKET_BUDGET_CENTS`
   per ticket, read by the meter. Past one, the Lead reports it; a ticket that is
   delivering keeps going. Paperclip's own agent budget cancels live
   runs when it trips, and its pause does the same; on a remote agent host no later run
   resumes the cancelled conversation, so a cancelled run keeps only what it pushed. The
   built-in budget is therefore at most a far-off fuse (`PAPERCLIP_FUSE_BUDGET_CENTS`,
   unset by default), and `paperclip_company.py pause` / `resume` is the emergency
   switch. A breaker and a process reaper on the hosts are the user's to install
   ([`paperclip-mode.md`](../paperclip-mode.md) adoption step 6).

The starting soft budget is 4,000 cents per agent per month: twice what the session that
wrote this cost, priced at the rate the evidence board recorded (about 33M tokens read,
near $18). It is a starting number, meant to be changed in the project's variables.

## Mechanisms

| Rule | What makes it mechanical |
|---|---|
| The board is looked at every four hours | The `board-review` routine, created by `paperclip_company.py sync` |
| Counting costs nothing | The meter is a script; its thresholds are `BOARD_METER_<NAME>` variables |
| The hosts are set up, and kept current, by one script | `scripts/configure_paperclip.sh` (framework-owned): the board's sync, the reaper and its timer on the agent host, housekeeping and its timer on the Paperclip server; `--status` exits 1 on any difference, and the session-start sync NOTICEs when the hosts were never configured or their copies are stale. It is the framework's, not each project's, so that every project is configured the same way: paths, unit names and what runs are fixed, and only the hosts, the agent user and the intervals are variables |
| A stuck queue, or a ticket whose run died, is picked up within minutes | `board_meter.py --housekeep` on a five-minute timer on the Paperclip server, installed by `configure_paperclip.sh` (adoption step 6); the Lead reports a `queued-stale` it still sees |
| Housekeeping does not feed a host that fails every run | `board_meter.py` reports `runs-all-failing`; `--housekeep` exits 1, wakes no ticket, and wakes the Lead as a probe every `PROBE_MIN` until a run succeeds |
| What a dead run leaves on the agent host is ended | `agent_host_reaper.py --kill` on a timer `configure_paperclip.sh` installs on the agent host (adoption step 6); it ends only process trees under no live run, and on a full host it sets age aside |
| What filled the host is named | The reaper's log on the host, one line per tree ended; the Lead reads it on a `host-probe` wake — English-only |
| Spend past a budget is seen, and kills nothing | The meter lists tickets and agents past their soft budgets; nothing sets Paperclip's hard budget unless the fuse variable is set |
| Everything can be stopped at once | `paperclip_company.py pause`, a board operation that cancels live runs — the emergency switch |
| The Lead acts only when switched on | `PAPERCLIP_LEAD_ACTS`, read by the agent — English-only, see below |

## Honest ceiling

- **Unexercised against a live board:** the new agent, the routine, the budget field on
  create and update, `pause` / `resume`. The endpoints were read from Paperclip's source
  (`POST /agents/:id/pause`, `/resume`; `budgetMonthlyCents` on the agent;
  `POST /heartbeat-runs/:runId/cancel`), not called.
- **Stopping a run and pausing an agent are board-only in Paperclip.** The Lead can do
  them only where the project routes it board credentials; otherwise a stop is a triage
  file for the human.
- **`PAPERCLIP_LEAD_ACTS` is read by the agent, not enforced.** With acting off, nothing
  but its instructions keeps the Lead from blocking a ticket.
- **A miss the post review finds waits on the Strategist reading the rundown.** Nothing
  checks that it was read.
- **The Lead's confidence figure is self-rated.**
- **The thresholds are guesses** from two weeks of one board.
- **The reaper is proven on one agent host, in its plain mode.** On ThankMu it ended
  379 leftover processes (4,071 threads to 23) and runs from a timer. With seven runs
  in flight there, two over an hour old, it listed nothing of a live run: the run's
  processes and its detached bridge carry the run id. Its full-host mode has run in a
  test container only.
  It tells a live run by its `sshd` ancestor, its login session and its run id; where
  Paperclip reaches the host another way, `REAPER_LIVE_ROOT` must be set or it sees no
  run as live.
- **It can still end part of a working run that it cannot tie to the run.** Paperclip's
  bridge server is detached from the run's connection, and for a day the reaper ended
  it on six working runs at 30 minutes old, cutting each off from its board. The bridge
  is now kept by name for twelve hours and anything carrying a live run's id is kept;
  a detached helper with another name, started outside the run's directory, is not.
- **`configure_paperclip.sh` is proven on one project.** On ThankMu it installed both
  hosts as its dry run said, a second run changed nothing, and housekeeping runs under
  `DynamicUser` with the root-only key file. The NOTICE for
  stale copies trusts a stamp the script leaves on the founder's machine: it knows what
  was installed from there, not what is on the hosts now.
- **Housekeeping's board key sits in a root-only file on the Paperclip server.** A
  board key is an instance admin; that server already holds the instance.
- **The probe wake is unexercised on a live board:** a wake that names no ticket, and
  whether the Lead reads the log well enough to name the right ticket.
- **`runs-all-failing` held housekeeping for hours after a Paperclip restart** (2026-12-03):
  the restart ended five runs at once, and the hold waited for a retry to finish. It now
  lifts when a run created after the last failure has been alive five minutes. Tested
  against a stand-in board only.
- **`runs-all-failing` needs failures on two agents.** One agent failing alone is left
  to the per-ticket limit of two wakes. A Lead whose own runs fail for another reason
  (an environment lease) never lifts the hold; a person then wakes one ticket.
- **The reaper treats the leftovers, not what makes them.** A cap on each run's
  processes would stop one run filling the host; none is set.
- **Housekeeping harmed a busy board on its first evening.** It cancelled seven runs
  that were only waiting behind their agent's other runs, four of them the founder's
  presses, and skipped every wake for an agent that was running anything. A queued run
  is now stale only while its agent has a free slot (fewer running than the board's
  `maxConcurrentRuns` for it), and a busy agent is woken like any other. On ThankMu a
  pass with five runs queued behind a full agent cancelled nothing; a stale run on a
  live board has not yet been seen under the new rule. The cancel and the wake were first done by hand; the wake request's shape was read from Paperclip's source. The wake for a run
  that died was added after one sat two hours on a live board (THA-119) and has not run
  there. Nothing checks that a
  project scheduled it, beyond the Lead seeing a stale queued run four hours later.
- **The meter does not see the git host** (a mergeable MR on a waiting ticket, a cancelled
  pipeline a run is polling), and Paperclip records no cost on some runs, so `over-budget`
  under-counts.
- **Labels on a ticket were not found in Paperclip's update route,** so a block is
  recognised by its blocker text, not a `wasteful` label.
- **The breaker, the reaper and the alarm on the review itself are not shipped.** They are
  host state; adoption step 6 says what they do.
- **The Lead is a Paperclip-only role.** There is no "you are the Paperclip Lead" chat
  session, so it is not in CLAUDE.md's Roles table or the re-orient hook.

## Consequences

- A stuck or looping ticket is seen within four hours instead of ten days.
- The company gains an agent and a second routine; six short runs a day is the cost.
- The Strategist reads `docs/paperclip_lead/triage/` at session start.
- **Coherence surfaces, all in this change:** this ADR; `paperclip-lead.md`;
  `paperclip-mode.md` (§"The Paperclip Lead", §"Ending a run", the agents list, adoption
  steps 4 and 6); `paperclip/agents/fw-paperclip-lead/`, `paperclip/tasks/board-review/`,
  `paperclip/COMPANY.md` and `README.md`; `paperclip_company.py`; `board_meter.py` and the
  sync hook's stub list; `.env.example`; `dev_framework.md`; `context-management.md`;
  `strategist.md`; the interview's Block 4; `check-doc-weight.sh`.

## Alternatives considered

- **The Orchestrator on a routine:** it already looks at its own tickets; the review has to
  be able to judge the Orchestrator's work too.
- **An agent that counts for itself:** tokens every cycle to count what a script counts.
- **Blocking from day one:** the thresholds have been seen against one board.
- **Stopping a long run, or holding back a ticket past its budget:** both act on cost, and
  a stopped run on a remote agent host loses its conversation and anything unpushed.
- **Budgets hard-coded in the script:** a budget is a project's decision.
- **Paperclip's built-in budget as the cap:** it cancels whatever is coding when it trips.
- **Children allowed for oversized work, charged to the parent** (the pitch's splitting
  rules): superseded by one ticket stays one ticket
  ([FWADR-040](fwadr-040-paperclip-mode.md)).
