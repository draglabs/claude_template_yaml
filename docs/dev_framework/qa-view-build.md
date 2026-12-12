# Building the QA view

How a project builds the QA bubble and the view behind it, so that a second project
builds it without looking at the first. The framework carries the description, the exact
formats and the test cases; it carries no code, because the view is a module in each
project's own stack ([FWADR-042](adrs/fwadr-042-qa-view-release.md)). What the view is
for is in [`dev-environment.md`](dev-environment.md) §"The QA view" and §"Release by
approval"; this is the build guide. Read on demand by whoever builds or reviews the view.

**A ticket never points at another project's repo as the reference.** Agents cannot read
it and should not. What is worth sharing between projects is written here.

## The bubble

The way in, on every page of a dev site.

- **Where:** fixed in the upper left corner, 16 px from the top and from the left, above
  all page content, at phone and desktop width. It stays put when the page scrolls.
- **What:** a 44 px circle labelled `QA`, with the accessible label "Open the QA view".
  Pressing it opens the view **as an overlay over the page the stakeholder is on**, so
  the thing under review stays behind it. It is built as a plain link to `/qa`: where
  script does not run, the link opens the view as a page.
- **Look:** colours and type come from the project. Position, size and label do not, so
  the stakeholder finds it in the same place on every project.
- **When:** rendered by the app's outermost layout when `QA_VIEW` is `on`. With `off` it
  is not in the page at all, and `/qa` answers 404. `QA_VIEW` has no default: a missing
  value stops the app at start.
- **Cost:** the bubble loads nothing. The view's data is fetched only when the bubble is
  pressed or `/qa` is opened, because the view calls the board or the git host.

### The overlay

- A panel over the current page, with the page dimmed behind it: full screen at phone
  width; at desktop width a column from the left edge, no wider than the view itself,
  so the page stays visible beside it.
- It shows the same server-rendered view as `/qa`, fetched when the bubble is pressed. It
  is one view shown two ways, never a second implementation.
- It closes with a close button, the Escape key, or a press on the dimmed page, and
  leaves the page where it was: same scroll position, nothing reloaded. Focus moves into
  the panel on opening and back to the bubble on closing.
- An action inside it (a mark, feedback, the release) posts as it does on the page and
  the panel shows the result; the overlay stays open and the page behind is untouched.
- The bubble stays visible while the overlay is open and closes it when pressed again.

## The view

Two shapes, by whether the project runs on a Paperclip board. A project builds one.

| | Without a board | On a Paperclip board |
|---|---|---|
| Organised by | checklist item | ticket waiting for the stakeholder |
| State lives | in comments on commits, on the git host | on the board's tickets; unsent notes in the app |
| Opening it reads | the git host | the board, and nothing from the git host |
| The stakeholder's word | approved, rejected or postponed, per item | "QA complete" and "Accept", per ticket |
| The release | Approve release, one comment on the commit | the same |

The board shape exists because the checklist shape reads every commit since the last
release: one project's view took 15.8 seconds to open at 137 unreleased commits, and it
had no natural place for the two presses a board ticket waits on. The user: "the overlay
itself needs to be organized into sections, one section per branch/pull/ticket", and
"it only applies to paperclip projects".

In both shapes the content is the same in the overlay and at `/qa`: a single column no
wider than a comfortable line of text, readable on a phone. Every action is an ordinary
form post that returns to the view with a result, so `/qa` works without client-side
script.

**A press works in place.** Where script runs, a press or a saved note replaces its own
section and nothing else: the page does not navigate, and the scroll position does not
move. The user: "every click results in a hard reload... as opposed to just working
smoothly in place, requiring me to scroll back here to click on the next button." Where
script does not run, the post returns to the section that was pressed.

**The result of a press is shown where it was pressed,** in the place of the button, and
stays until the next load: what was recorded, or the one sentence why it was refused.
Never only at the top of a redrawn page.

**A press that can do nothing is not offered as live.** A button with nothing to send
(Notify the team with no draft) is absent. Approve release, which the stakeholder looks
for, is always shown: greyed out, with the reason beside it, while it cannot work.

### Without a board: by checklist

Top to bottom:

1. **Header.** "QA", the title "Release checklist", the deployed commit in full, whether
   it is `main`'s head, and a link back to the site.
2. **Result of the last action,** when there is one: one sentence ("Saved." / "The git
   host did not accept that. Nothing was saved; try again.").
3. **What was tested.** The harness result for the deployed commit: each suite and case by
   its plain-language title, passed, failed or skipped, with a one-line reason for
   anything not passed. Nobody marks this list. No result for this commit is said in
   words, not shown as green.
4. **The checklist: everything not yet released.** One card per item (§"Which items
   show, and which marks count"):
   - the title, and a status pill: **To check**, **Approved**, **Rejected** or
     **Postponed**, followed by who made the mark, and, when the mark was made on an
     earlier commit than the one deployed, that commit's short id and how many commits
     ago ("Approved by dana on `1a2b3c4`, 3 commits ago");
   - "carried from `<version>`" on an item that was released without being approved;
   - the detail line: what to look at and what right looks like;
   - the notes already written on this item, oldest first, each with its author and time;
   - a note box and four buttons: **Approve**, **Reject**, **Postpone**, **Send
     feedback**. The button for the item's current state is filled; the others are
     outlined. Reject and Send feedback need a note; Approve and Postpone take one
     optionally.
5. **What changed.** The PRs merged since the last release, each a link to the git host.
6. **Still behind a flag,** where the project uses feature flags. Every flag in the
   code's list at the deployed commit: its name, its work item and how long ago it was
   added. These are released switched off.
7. **Anything else.** General feedback since the last release, each with the commit it
   was written on, then a box and a Send feedback button.
8. **Release.** A release name, filled with the next patch after the highest release
   tag (`v0.0.1` when there is none), a release comment, filled with the PRs merged
   since the last release, and **Approve release**, greyed out with its reason until
   the repo has its `release` job. Above it, one sentence on
   where things stand. When anything is unsettled, pressing the button shows exactly what
   and asks for confirmation; nothing disables it. After approval the box says "Approved
   as `<version>`; waiting for the release job", then "Released as `<version>`".

With several code repos, sections 3 to 5 repeat per repo under the repo's name, and
section 8 releases one repo at a time.

**When the git host cannot be read,** the page shows the header and one sentence saying
so, and nothing else. It never shows a checklist with guessed state.

### On a Paperclip board: by ticket

There is no `qa/checklist.yaml` and no walk over commits: what the stakeholder checks is
a ticket, and what to look at is the builder's own words on it. Top to bottom:

1. **Header.** "QA", the deployed commit in full, and a link back to the site.
2. **Result of the last action,** when there is one: one sentence.
3. **Waiting for you.** One section per ticket that is `in_review` and carries
   `fdr_qa_1` or `fdr_qa_2`, read from the board, the longest-waiting first. No ticket waiting is said in words. A
   section holds:
   - the ticket's id, the board project it belongs to and its title, linked to the
     board, and its round: "First look" or "Final accept". The user: "i just need to
     know what codebase the ticket touched";
   - a one-paragraph summary under the title: the `**What:**` paragraph that opens the
     planned item. The user: "below that should be a brief one paragraph summary of the
     ticket";
   - **what to try:** the latest comment on the ticket whose first line is
     `## What to try` (§"The comments on a ticket"). In the second round, the refactor
     developer's `## Review` comment under it, folded. Neither found is said in words,
     with the link to the ticket;
   - the notes already sent on this ticket in this round, oldest first;
   - his unsent notes, each with a delete, then a note box and **Save note**. An unsent
     note is a draft in the app's own database under his sign-in. It reaches nobody: a
     sent note starts a run, so a note is not a comment until he sends it;
   - **Notify the team (n),** shown only when the ticket has a draft. It posts that
     ticket's drafts as one comment, first line `QA notes`, and in the same update
     assigns the ticket, `in_progress`, to whoever made the round: on `fdr_qa_1` the
     agent that wrote the latest `## What to try` comment, with `dev_build`; on
     `fdr_qa_2` `FW_Refactor_Developer`, with `dev_refactor`. One press, one wake: that
     agent fixes what the notes say and hands the ticket back in the same round;
   - **QA complete** in the first round, **Accept** in the second with a "keep the flag"
     tick beside it. It posts one comment whose first line is `QA complete`, `Accept` or
     `Accept, keep the flag`, with the ticket's drafts under it as the note. **QA
     complete** also, in the same update, swaps `fdr_qa_1` for `dev_refactor` and
     assigns the ticket, `in_progress`, to `FW_Refactor_Developer`. **Accept** also, in
     the same update, swaps `fdr_qa_2` for `lead_review` and assigns the ticket,
     `in_progress`, to `FW_Paperclip_Lead`. The assignment starts the agent's run: a
     waiting ticket is assigned to the stakeholder, and a comment alone wakes nobody.

   **Not yet started.** Under the waiting tickets, one row per `backlog` ticket: its id,
   project and title, and **Start**. A new ticket is cut into `backlog`, assigned to its
   builder, and the board wakes nobody for it. Start posts one comment whose first line
   is `Start` and, in the same update, sets `todo`, which wakes the builder, or
   `blocked` when the ticket has an open blocker; the board starts that one when its
   blocker closes.

   **A section starts collapsed, and only the long comment is inside the fold.** The
   notes, the note box and the buttons are always in view. The user: "I should not have
   to click the arrow to open the ticket, to write into the ticket and make a note,
   click QA complete etc. The expansion is specifically for hiding the verbose last
   message coming from paperclip."

   **A pressed ticket keeps its section until its next check is ready,** and says where
   it is, from one read of the board's runs:
   - **Queued:** "waiting for <agent>, N ahead".
   - **Running:** "being worked on for N minutes".
   - **Nobody on it:** no run for the ticket for more than a few minutes. Said in plain
     words: it means something has gone wrong.

   That read is shown when it arrives and never holds the page. On 2026-12-02 four
   presses were cancelled behind the page and it showed nothing.

   Every comment the view posts ends with who pressed and the deployed commit. A draft
   is deleted when its comment is accepted by the board and kept when it is not, so
   nothing is sent twice and nothing is lost. The buttons are shown to, and accepted
   from, a named person's own sign-in only: never the harness's user or a shared account.
4. **What was tested.** The harness result for the deployed commit, read from the app's
   own run record: each suite and case by its plain-language title, passed, failed or
   skipped. No result for this commit is said in words.
5. **Still behind a flag.** Every flag in the code's list at the deployed commit: its
   name, its ticket and how long ago it was added. These are released switched off.
6. **New Ticket, and planning tickets waiting for you**
   ([FWADR-047](adrs/fwadr-047-planning-tickets.md)). First a note box and Save note,
   for what belongs to no waiting ticket, and **Notify the team (n)** when there is a
   draft: one new ticket in the board's Planning project (`QA_BOARD_PLANNING_PROJECT`),
   assigned to `FW_Strategist`, its description `New ticket` on the first line and the
   drafts under it. Then one section per open ticket of that project carrying
   `fdr_question` and assigned to `FW_Strategist`, the longest-waiting first:
   - the ticket's id and title, linked to the board, and its stage: "Planning" or
     "Written, ready to cut";
   - **the Strategist's last comment, and nothing else of the ticket.** The rest is one
     link away on the board;
   - his unsent notes, the note box, Save note and **Notify the team (n)**, as in
     section 3: one comment, first line `QA notes`;
   - one button. **Write the ticket** while no comment of his on the ticket starts
     `Write the ticket`; after that, **Cut the ticket**. It posts one comment with that
     first line and the ticket's drafts under it, and in the same update clears
     `fdr_question` and sets `in_progress`. The comment wakes the Strategist; the
     ticket is not reassigned.

   A planning ticket leaves the list when it is pressed and returns when the Strategist
   next asks. One that was cut is closed and does not return.
7. **Release.** One row, closed when the view opens. Opening it is the only thing in
   this shape that reads the git host: the head of `main`, the tags, and the harness and
   approval comments on the deployed commit. It then shows the release name, the
   release comment, **Approve release** and one sentence on where things stand. Both
   fields arrive filled in and can be changed: the name with the next patch after the
   highest release tag, the comment with one line per ticket accepted since the last
   release (its id and title) and one per ticket that ships off. The comment travels as
   the approval's note and becomes the tag's message. **Until the repo has its
   `release` job, the button is greyed out with "the release job is not built"** beside
   it; nothing else greys it. Unsettled here means a harness
   suite failed or skipped, no harness result, or dev behind `main`. Tickets still
   waiting are listed and never block: "ships off" when the work is behind a flag,
   "live without your accept" when the ticket is `flag: none`.

With several code repos, sections 4, 5 and 7 repeat per repo under the repo's name.

**When the board is slow,** the view shows the last list it read, with its age in
words, and reads again behind it. **When the board is down** and there is no list to
show, sections 3 and 6 are replaced by one sentence: the board cannot be reached, and a
comment written on the ticket itself still works. The rest of the view stays. It never
shows a guessed list.

**A project moving from the checklist shape** does not migrate its items. It keeps them
in a closed section until its next release, **read-only: no buttons,** under one
sentence that these no longer decide a release. Then it removes the section and the
file.

## Build it in three steps

Each step is one ticket and leaves something the stakeholder can use.

Without a board:

| Step | What it adds | What it needs |
|---|---|---|
| 1. Bubble and read-only view | The bubble and its overlay; sections 1, 3, 4 (without buttons), 5 and existing notes | `QA_VIEW`; a read token for the git host. No login. |
| 2. Marks and feedback | The buttons and note boxes; the result sentence | The dev login (`SITE_ACCESS=restricted`); the token may write commit comments |
| 3. Approve and release | Section 8; the comment webhook; the `release` job | The release token, scoped to that job; protected release tags |

On a Paperclip board:

| Step | What it adds | What it needs |
|---|---|---|
| 1. Bubble and read-only view | The bubble and its overlay; sections 1, 3 (without notes or buttons), 4 and 5 | `QA_VIEW`; `QA_BOARD_API_KEY`. No login. |
| 2. Notes and the presses | Drafts, Notify the team, QA complete, Accept, section 6 with its two presses; the result sentence | The dev login (`SITE_ACCESS=restricted`); one table for drafts |
| 3. Approve and release | Section 7; the comment webhook; the `release` job | A git token that reads and comments; the release token, scoped to that job; protected release tags |

A project has a bubble after step 1.

## The parts that are the same in every project

These make one project's view, agents and release job readable by another's.

### `qa/checklist.yaml` (without a board)

At the root of each code repo, read at the deployed commit, built into the image.

```yaml
items:
  - id: phone-width          # permanent; lowercase letters, digits and dashes
    title: The page reads well on a phone
    detail: Narrow the window. Nothing is cut off and nothing scrolls sideways.
    from: W-E6               # the W-item or issue this came from
```

`id` and `title` are required; `detail` and `from` are optional text. An id is never
reused for a different check. The id `general` is reserved. A missing file, an empty
list, a repeated id or a malformed id fails the build.

### The comments on a ticket (on a Paperclip board)

The view and the agents find each other's comments by a fixed first line, alone on its
line, with nothing before it.

| First line | Written by | Means |
|---|---|---|
| `## What to try` | the builder, when it sets `fdr_qa_1`; the refactor developer when what to try has changed | what the stakeholder should look at, and where |
| `## Review — <ticket>` | the refactor developer, when it sets `fdr_qa_2` | what the review found and did |
| `QA complete` | the view, for the stakeholder; or the stakeholder by hand | the first round is passed |
| `Accept` / `Accept, keep the flag` | the same | the second round is passed |
| `QA notes` | the view, for the stakeholder | notes to fix; the ticket stays in its round |
| `Start` | the view, for the stakeholder | a `backlog` ticket may be built |
| `New ticket` | the view, as the first line of a new planning ticket's description | a request from the New Ticket box |
| `Write the ticket` | the view, for the stakeholder; or the stakeholder by hand. Never an agent | planning ticket, first press: the Strategist writes the work item for his review |
| `Cut the ticket` | the same | planning ticket, second press: the Strategist creates the ticket, or adds the work to a running one |
| `## Added work` | the Strategist, on a running ticket, after `Cut the ticket` | a work item added to that ticket, for its holder to build |

**How an agent tells a planning ticket's stage:** by the first line of the
stakeholder's last comment. The view tells it by whether any comment of his starts
`Write the ticket`.

On a board the only comments on commits are `qa:harness` and `qa:approve`, below.

### The comment on a commit

Every mark, note, harness result and approval is one comment on the deployed commit,
written by the QA token's bot user:

```
qa:item phone-width rejected
by: dana

> The menu covers the logo below 400 px.
```

- **Line 1** is one of: `qa:item <id> approved|rejected|postponed`, `qa:feedback <id>`,
  `qa:feedback general`, `qa:harness pass|fail|skip <run-url>`, `qa:approve <version>`.
  Single spaces, nothing after the last word. A version is `vMAJOR.MINOR.PATCH`.
- **Line 2** is `by: <user>`: the dev-site user who acted, or the harness's own user.
  Line breaks in a user name are removed before writing.
- **An approval of something unsettled** has a third line, `overrides: <a>,<b>`, naming
  each: an item id, `harness`, `no-harness`, `behind-main`.
- **An approval that releases items not approved** has a line `carried: <a>,<b>` after
  that: every checklist item shown at approval that was open, rejected or postponed.
  Those stay on the list after the release.
- **The note** follows a blank line, each line quoted with `> `, and every `@` followed
  by a zero-width space, so the git host runs no command from it and notifies nobody.
  Reading it back removes both.

### Reading comments

- Only comments by the bot user count. Anything whose first two lines do not parse is not
  a QA comment and is ignored, including a QA line that appears inside a note.
- Order by the comment's time as an instant, never as text; ties keep the host's order.
- A mark for an id not on the deployed commit's checklist is ignored. An item with no
  mark is "to check". A mark's note is shown with that item's feedback.
- The latest `qa:harness` **on the deployed commit** is its result, and the latest
  `qa:approve` on it is its approval. Neither carries from another commit.

### Which items show, and which marks count (without a board)

Dev redeploys on every merge, so a mark has to outlive the commit it was made on, and
the list has to shrink when work is released.

- **Marks count since the last release.** A mark is written on the deployed commit. The
  view reads the QA comments on every commit of `main` after the last release tag, up to
  the deployed commit, as one list: the latest mark on an item wins, whichever commit it
  is on. Feedback is gathered the same way.
- **An item leaves the list when it is released approved.** Nobody edits the file to
  remove it. The view reads `qa/checklist.yaml` at the last release tag and that
  release's approval: an item that was on the checklist at the tag is not shown, unless
  the approval names it under `carried:` (an approval from before that line existed
  carries the item ids in its `overrides:`). A carried item starts again at "to check".
- **A released check that needs looking at again is a new item with a new id.**
- **No release tag yet:** every item shows and marks are read from the start of `main`.
- **A limit, said out loud.** The view reads at most 200 commits back. When there are
  more, it says so above the checklist; it never shows a shorter history as the whole.
- Comments on a commit that is no longer deployed do not change, so the view may keep
  them for as long as it runs; only the deployed commit is read fresh each time.
- The `release` job reads marks the same way when it checks what is unsettled.

The cases in [`_stubs/qa/grammar-cases.yaml`](_stubs/qa/grammar-cases.yaml) say this
exactly. Copy the file into the repo and make the parser's tests read it: a port in any
language proves it reads the same comments by passing the same cases.

### Settings

| Name | Values | Meaning |
|---|---|---|
| `QA_VIEW` | `on` / `off`, required | Whether the bubble and `/qa` exist. `on` on dev only. |
| `SITE_ACCESS` | `restricted` / `open`, required | Dev is `restricted`: per-user passwords. |
| `QA_GIT_TOKEN_<REPO>` | secret | One token per repo, the lowest role that reads commits and writes commit comments. |
| `QA_BOT_USER_ID` | number | The token's own user; only its comments count. |
| `QA_BOARD_API_KEY` | secret | Paperclip board only: a person's key, for a user made for the view and limited to the one company. It reads the waiting tickets and their comments, comments on a ticket, sets a ticket's status, labels and assignee (Start, Notify the team, QA complete, Accept, the two planning presses), and opens a planning ticket. Nothing else. |
| `QA_BOARD_PLANNING_PROJECT` | name | Paperclip board only: the board project whose tickets are planning tickets. The same name as `PAPERCLIP_PLANNING_PROJECT`. |

Names beyond these are the project's. All of them are `env.yaml` entries routed to the
dev environment only ([FWADR-041](adrs/fwadr-041-env-yaml.md)).

### What the view asks the board

Per load: the `in_review` tickets carrying `fdr_qa_1` or `fdr_qa_2`, the `backlog`
tickets, the Planning project's
open tickets carrying `fdr_question`, the comments of each, and, when a ticket has
been pressed, the board's runs once.
Per press: one comment; for Start, QA complete, Accept, Notify the team on a waiting
ticket and the two planning presses, one ticket update; for New Ticket, one new ticket. The tickets' comments are read side by side, never one after another.

### What the view asks the git host

On a Paperclip board, only when the release row is opened or pressed: the head of
`main`, the tags, the comments on the deployed commit, and "add a comment to this
commit". Without a board, reads and one write, per repo: the head of `main`; the tags; the commits after the last
release tag; the comments on each of those and on the tagged commit; `qa/checklist.yaml`
at the tag; the PRs merged since the tag; and "add a comment to this commit". The token
can do nothing else: no push, merge, tag or settings.

## What to test

Tier 1, no network: the checklist loader's refusals; the grammar cases; the state built
from a list of comments; the carry cases (marks across commits, items released); the
next version; that a post from another origin is refused;
that `/qa` is 404 and the bubble absent with `QA_VIEW=off`. On a board, in place of the
checklist and carry cases: the sections built from a list of tickets and comments; the
latest `## What to try` is the one shown; a draft is not a comment until a press; one
press posts one comment and removes exactly the drafts it sent; a refused post keeps
them; Notify the team is absent with no draft; a planning ticket shows only the
Strategist's last comment; its button is Write the ticket until a comment of his starts
so, then Cut the ticket; a new ticket lands in the Planning project; a press from a shared account is
refused; a slow board shows the last list with its age; the board unreachable shows
the sentence; opening the view makes no call to the git host; a press changes its own
section, shows its result there, and the page neither navigates nor scrolls; a pressed
ticket stays listed as queued, running or nobody on it; a collapsed section still shows
its note box and buttons; Approve
release is greyed with its reason when there is no release job; the release name and
comment arrive filled in. The release job's checks
(`dev-environment.md` §"Release by approval", step 3) get their own cases, one per check.
