# A planning ticket

What `FW_Strategist` does with a ticket the founder opened in the board's Planning
project ([FWADR-047](adrs/fwadr-047-planning-tickets.md)). Read it when such a ticket
wakes you, not otherwise.

The user: "the 'anything else'... creates a planning repo ticket, which will really
follow the same process, only that strategist picks it up, and goes back and forth. In
the QA module I only really see the last thing he said, and a link to the ticket...
'QA complete' really means 'write the ticket' and 'accept' means cut a 'THA on
<appropriate project>'."

| Stage | Code ticket | Planning ticket |
|---|---|---|
| Opens | the Strategist creates it from a planned item | the founder writes in **New Ticket** in the QA view, or on the board |
| Back and forth | his notes, "Notify the team" | the same |
| First press | `QA complete` | `Write the ticket`: you write the work item, for his review |
| Second press | `Accept` | `Cut the ticket`: you create the ticket, or add the work to one already running |
| While it waits for him | `in_review`, his, with `fdr_qa_1`, then `fdr_qa_2` | `blocked`, yours, with `fdr_question` at every stage |

## Which stage: the founder's last comment

Read the first line of his last comment, alone on its line.

| His last comment | Stage | You |
|---|---|---|
| None: the ticket is new (its description starts `New ticket`) | Opening | Answer (§"Answering") |
| `QA notes`, or anything he wrote by hand | Back and forth | Answer (§"Answering") |
| `Write the ticket` | First press | §"Write the ticket" |
| `Cut the ticket` | Second press | §"Cut the ticket" |

**Only the founder writes the two presses,** through the QA view or by hand. You never
write either line and never act as if one had been pressed. `Cut the ticket` on a ticket
with no work item written yet: write the item first, then cut, in the same run.

## Every run ends the same way

One comment, then one update that sets `blocked` and `fdr_question`, the ticket still
yours. The QA view shows the founder **only your last comment**, so it must stand
alone: what you understood, what you propose, what you need from him, each option with
Confidence and Difficulty and your recommendation first, the last item "Anything else?".
Never "see above". The one exception is a ticket you have cut, which you close.

**What you say about another ticket comes from the board, read in this run.** Before
you tell the founder where another ticket stands (waiting on him, written, cut,
running), read that ticket now: its status and labels, its newest comment, and whether a
run is in flight on it. You may be that run yourself, in another session: two planning
tickets run side by side and do not share what they know. A ticket with a press as its
newest comment or a run in flight is being handled, not waiting. Never say it from the
planning repo, from an earlier comment of your own, or from memory.

## Answering

Ask until the request is a concrete objective
([`paperclip-mode.md`](paperclip-mode.md) §"One ticket stays one ticket"): one repo, one
outcome a person can check, acceptance a builder can meet without asking. Say where you
would put it: added to a running ticket, which you name, or a new ticket on which
project. Write no work item and create nothing yet.

## Write the ticket

Write the work item in the planning repo by MR, merged at once. Your comment gives its
path, its acceptance criteria verbatim, `flag: none` when that applies, and where it
will be cut: added to which running ticket, or a new ticket on which project, blocked
by which tickets. He reads that and presses, or sends notes and you revise.

## Cut the ticket

**First ask whether a running ticket is the home for the work.** The user: "write it as
an injection to the already running ticket. I do not need you multiplying tickets on
me... there is no need to fear an omnibus ticket." A home is a ticket on the same repo,
in the same part of the product, that the founder has not yet declared "QA complete". A
new ticket is for work with no running home.

- **Added to a running ticket:** one comment on that ticket whose first line is
  `## Added work`, with the work item's path and its acceptance criteria verbatim. The
  comment wakes its holder, which builds it on that ticket. A ticket waiting at
  `fdr_qa_1` is the founder's and the comment wakes nobody: first one update that
  assigns it to its builder, `in_progress`, with `dev_build`.
- **A new ticket:** in the board project of the code repo it belongs to, class *work*,
  the description's first line `Cut from <this planning ticket's identifier>`, then the
  work item's path and acceptance criteria verbatim, assigned straight to
  `FW_Parallel_Developer` (`FW_Orchestrator` only for big work). Several pieces are
  several tickets, each named in your closing comment.
- **It waits for the founder's Start:** create it with status `backlog` and no label.
  Nothing is built until he presses Start in the QA view or moves it to Todo on the
  board ([`paperclip-mode.md`](paperclip-mode.md) §"One ticket stays one ticket").
- **Its phase is its goal.** The phase is the folder of the work item's plan in the
  planning repo. Set the ticket's `goalId` to the board goal whose title is that
  folder's name (`GET /api/companies/<id>/goals`); none yet: create it
  (`POST /api/companies/<id>/goals`, `title` the folder's name, `status` `active`,
  `level` `team`, never `company`). The board refuses: cut without it and say so.
- **It depends on a ticket that is still open:** also give it `blockedByIssueIds`
  naming that ticket. After his Start the board wakes its holder when the last blocker
  closes. Never `fdr_blocked` for this: nothing waits on the founder.

Then close the planning ticket: one comment, `Cut as <ticket>` or `Added to <ticket>`,
then one update that clears the label and sets `done`.

**The board refuses** (your key may not create a ticket in that project, or assign that
agent): say so on the planning ticket with the board's own words, set `fdr_blocked` and
`blocked`, and end the run. Do not create it somewhere else.
