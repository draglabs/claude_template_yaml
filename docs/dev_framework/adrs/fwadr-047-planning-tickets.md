# FWADR-047: A new request is a planning ticket, checked by the founder in two presses like a code ticket

**Status:** accepted; not yet run on any board
**Date:** 2026-12-03
**Deciders:** user (framework author) + Template Developer, from a design the user agreed with the ThankMu Strategist
**Piloted in:** none yet. ThankMu is building the view's half (THA-157).

## Context

The QA view on a board had an "Anything else" box that opened one ticket for the
Strategist ([FWADR-042](fwadr-042-qa-view-release.md)). What happened to that ticket
afterwards was unspecified: the founder had no place to read the Strategist's answer
but the board, and no press that said "now write it" or "now start it".

The user (2026-12-02): "the 'anything else' that sounds to me like it creates a planning
repo ticket, which will really follow the same process, only that strategist picks it
up, and goes back and forth, in the QA module i only really see the last thing he said,
and a link to the ticket, i reply we go back and forth though the 'send to the team'
button... 'qa complete' really means 'write the ticket' and 'accept' means cut a 'THA on
<appropriate project>'. that means the planning repo is always treated a little
different than a normal code repo, but it follows the same arc of stages, even though
for a planning/strategist ticket the stage names are different."

## Decision

1. **The view's box is "New Ticket".** Sending it creates a ticket in the board's
   Planning project, assigned to `FW_Strategist`, the board's agent and not a chat
   session.
2. **A planning ticket follows the code ticket's arc under other names.** Back and forth
   by notes; first press **Write the ticket** (the Strategist writes the work item for
   his review); second press **Cut the ticket** (the Strategist creates the ticket on the
   right project, or adds the work to a ticket already running). Specified in
   [`paperclip-planning-ticket.md`](../paperclip-planning-ticket.md).
3. **`fdr_question` at every stage.** The user: "`str_question` if meant to be used by
   an agent looking for strategist feedback, `fdr_question` is meant for an agent looking
   for my feedback, by that measurement `fdr_question` is appropriate."
4. **The view lists only tickets waiting for him,** and for a planning ticket shows only
   the Strategist's last comment and a link to the board.
5. **Only the founder writes the two presses,** as with "QA complete" and "Accept"
   ([FWADR-045](fwadr-045-feature-flags-two-qa-rounds.md) decision 3). "Cut the ticket"
   is the agreement without which the Strategist creates nothing.
6. **A running ticket is asked first.** The user: "write it as an injection to the
   already running ticket, i do not need you multiplying tickets on me... there is no
   need to fear an omnibus ticket."
7. **A cut ticket waits for the founder's Start, once.** It is cut into `backlog`, with
   no label, assigned to its builder, and is not built until his Start sets `todo`; the
   user (2026-12-10), asked whether a cut ticket waits until he presses: "yes that is
   the idea." One that
   depends on an open ticket carries the board's blocked-by link too, and after his one
   Start proceeds by itself when the blocker closes. The user: "yes I definitely wanted
   it to proceed automatically." The board wakes the holder
   (seen on ThankMu's board on 2026-12-03: a run within 6 seconds, reason
   `issue_blockers_resolved`, the ticket left `blocked` for the holder to move), and
   `board_meter.py --housekeep` wakes it when that wake is lost (`blockers-closed`).

## Mechanisms

| Rule | Where |
|---|---|
| The Strategist's steps per stage | `paperclip-planning-ticket.md`, fetched when a planning ticket wakes it |
| The press comments and `## Added work` | `qa-view-build.md` §"The comments on a ticket" |
| The New Ticket box and the planning sections | `qa-view-build.md` §"On a Paperclip board: by ticket", section 6 |
| A blocked ticket's holder moves it and begins | `paperclip-mode.md` §"One ticket stays one ticket"; the builder's agent file |
| The lost wake | `board_meter.py`, signal `blockers-closed` |

## Honest ceiling

- **Nothing here has run.** No press has reached the board's Strategist, and no ticket
  has been cut by it.
- **Whether the Strategist agent's key may create a ticket in every project and assign
  another agent is not verified.** Refused, it says so with `fdr_blocked`.
- **The blocker wake was seen once,** for one blocker set `done`. A cancelled blocker
  and two blockers are untried.
- **The housekeeping backstop costs one read per blocked, unlabelled ticket a pass.** The
  board's ticket list does not carry a ticket's blockers (seen on ThankMu's board), so
  each such ticket is read singly for `blockedBy`. Tested against a stand-in board
  only; no lost wake has been caught on a real board.
- **English-only:** that the Strategist creates nothing before "Cut the ticket", that
  its last comment stands alone, and that it asks for a running home first.
- **What counts as a home** (same repo, same part of the product, not yet "QA complete")
  is the Template Developer's wording, not the user's.

## Consequences

- One more document, loaded only on a planning ticket, so the Strategist's standing
  load does not grow.
- The view needs the Planning project's name (`QA_BOARD_PLANNING_PROJECT`) and reads one
  more list per load.
- A planning ticket closes when it is cut. It is no longer kept open as the parent of
  what it became.

## Alternatives considered

- **`str_question` while a planning ticket waits:** that label asks the Strategist; here
  the Strategist asks the founder.
- **Always a new ticket at the cut:** multiplies tickets for one line of work; the user
  ruled it out.
- **`fdr_blocked` on a ticket that waits for another ticket:** it would list work under
  the founder's name that he can do nothing about.
