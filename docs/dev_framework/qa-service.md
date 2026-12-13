# The QA service

One service for every project's QA view, its harness record and its Release Manager
([FWADR-048](adrs/fwadr-048-central-qa-service.md)). The code is in the template repo
under `qa_service/`. **What the view shows and does is
[`qa-view-build.md`](qa-view-build.md) §"On a Paperclip board: by ticket"** with its
comment contract; this document says only what is different when one service serves it.

## Addresses

| Address | What is there |
|---|---|
| `https://qa.<project domain>/` | The QA view |
| `https://qa.<project domain>/status` | What is on dev and what is live, per app |
| `https://qa.<project domain>/harness/` | Every harness run for the project |
| `https://qa.<project domain>/release` | The Release Manager |
| `https://qa.<project domain>/bubble.js` | The bubble a project includes |
| `https://qa.<project domain>/healthz` | `{"ok": true}`, no sign-in |

One process serves every project. The front door (Caddy on the dev server) has one
site block per registered name, installed by hand when a project is registered, and
passes the request on with the host name intact. The service never writes the front
door's files. **The service
picks the project from the host name and from nothing else:** not a path, a header a
client can set, a cookie or a query. An unregistered name answers 404 with no body.

## A project's registration

One settings file per project on the server, `<QA_PROJECTS_DIR>/<project>.json`, written
by whoever administers the service. It holds facts and no code:

| Key | Meaning |
|---|---|
| `project` | Lower-case name |
| `qa_host` | The project's one host name |
| `dev_origins` | The dev addresses that may frame the view and whose pages carry the bubble |
| `board` | Paperclip base address, company, ticket prefix, the Planning project's name |
| `repos` | Each thing the project builds (an app, a website, a plugin): its name, its git host project, the board project its tickets are in, and its `dev_status_url` and `prod_status_url`, either left out for a thing with no running site (§"What is running where") |
| `pressers` | The usernames that may press |
| `harness_webhook` | Optional: what "run it again" calls |
| `links` | Optional: the bubble's slots. Each a label and an address in the project's own app (its test harness, its deploy page) |
| `releases` | The release buttons (§"The Release Manager") |
| `look` | Optional: colours and type |

Secrets are not in that file. `<QA_SECRETS_DIR>/<project>.json`, mode 600 and owned by
the service's user, holds the project's board key, a read-only git token per repo, the
token it sends to the app's two endpoints, the token the project's harness and release
job call it with, each repo's release token (§"The Release Manager"), its webhook secrets, and its users: a username and a password hash
each. The service
refuses to start when either directory is readable by another user. Nothing in a
secrets file is logged, shown on a page or returned by any call.

## Sign-in

A sign-in is **the host name, a username and a password**. A user belongs to one
project; the same username on another project is another user. Passwords are hashed
with a slow, salted hash and compared in constant time. A session is a cookie for that
host only, `Secure`, `HttpOnly`, `SameSite=Lax`, and lasts 30 days from sign-in. The
user: "qa.<theapp> is a valid web destination that requires login and can maintain a
session on a browser for 30 days." Signing out ends it at once. Five wrong passwords for a username
lock it for fifteen minutes.

Reading the view needs a sign-in. A press, a note and a release need a sign-in whose
username is in `pressers`; no agent and no shared account is ever a presser
([FWADR-045](adrs/fwadr-045-feature-flags-two-qa-rounds.md) decision 3).

## What a project provides

1. **The bubble include.** One line in the app's outermost layout, rendered only when
   `QA_VIEW` is `on`: `<script src="https://qa.<domain>/bubble.js" defer></script>`.
   Without script the layout renders a plain link to `https://qa.<domain>/`.
2. **One status call per app and environment** (§"What is running where"), or, for a
   thing with no running site, the same fields posted by its build.
3. **Its harness result,** posted after every dev deploy (§"Harness runs").
4. **CI that deploys on a release tag,** and protected release tags that only the service's release token may create (§"The Release Manager").
5. **DNS:** `qa.<domain>` pointed at the dev server.
6. **Its content-security policy,** where it has one: the dev site may load script
   from and frame `https://qa.<domain>` (`script-src` and `frame-src`), on dev only.

Nothing else. A project with an odd need meets its side differently; the service does
not grow a branch for it.

## What is running where

The user: "I would like to be able to see what the latest commit and publish date is
for dev and app... qa.<theapp> could have a status page that tells me what is live in
prod and what is on dev." And: "I would like to be able to register multiple projects
to the same company." One registration covers a company's every app (`repos`).

**The status call.** `GET` the app's `dev_status_url` or `prod_status_url` with
`Authorization: Bearer <the app token>`; on dev the login lets this one path through
with that token. Production answers behind the same token: a build's commit is not
public. The answer, the same shape in both places:

```json
{"app": "website", "environment": "dev", "commit": "<full sha>",
 "committed_at": "2026-12-02T21:14:00Z", "deployed_at": "2026-12-03T06:40:00Z",
 "version": null,
 "flags": [{"name": "new-checkout", "ticket": "ABC-12", "added": "2026-11-20"}]}
```

- `version` is the release tag on production and null on dev.
- `flags` is on dev only: the code's own flag list
  ([`coding-standards.md`](coding-standards.md) §"Feature flags"), with the date the
  list records.
- **The app asks git for nothing.** The build writes the commit and its date into the
  image; the deploy writes the time it went live.
- `app` and `environment` must match what was asked; a mismatch is shown as a fault,
  not as a status.

**A thing with no running site** (a browser plugin) cannot be asked. Its build posts
the same fields to `POST https://qa.<domain>/api/status` with the project's token when
it publishes. The service keeps the latest per app and environment. An app that can be
asked is asked; what it answers wins over anything posted.

**The status page,** `https://qa.<domain>/status`, signed in, one row per app:

- **On dev:** the commit, its date, when it was deployed, and the latest harness result
  for that commit.
- **Live:** the version, its commit, when it was published.
- **Between them:** how many commits dev is ahead, and the accepted tickets waiting for
  a release: tickets in the app's board project that carry `lead_review` or are `done`,
  last changed after the live build's `deployed_at`. The board's dates decide; a
  comment on an old ticket can list it again, and the page says the list is by the
  board's dates. The commit count is one read of the git host with the repo's read-only
  token, kept for ten minutes; the page shows the count's age.
- **An app that does not answer** is shown as not answering, with when it last did and
  what it said then. Never a guessed value.

The QA view's header, its flags section and the Release Manager's "what is live" all
read the same status.

## The bubble

**Adding the QA view to a project is adding one script.** The user: "I click on the
bubble on DEV and i get a slice of qa that i can interact with. like a script install.
so all we need to do to add paperclip QA to another project is like add a script." The
slice is a window over the page, served whole by the service; the project's app draws
none of it.

**The window is signed in by the service's own session,** the one the person got by
signing in at the QA address. The script carries no key: anything in a page's script is
readable by whoever can load the page. Not signed in, the window shows the sign-in.

**Slots.** The user: "the seam becomes giving the qa bubble slots where we can add
custom links that land into application owned things like the test harness or deploy
harness." The window lists the project's `links` under the service's own entries (the
QA view, the Release Manager). A slot is a link to a page the project's app owns and
draws; the service neither frames it nor reads it.

The service serves the script and the markup; a project writes neither. The bubble is
the guide's, in the place and at the size [`qa-view-build.md`](qa-view-build.md) §"The
bubble" gives. Where the page's site and the QA
address share a registrable domain, it opens the view as an overlay in a frame;
elsewhere it opens the view as a page. The service allows framing by the project's
`dev_origins` only and by no other origin.

**The script draws nothing on a page whose origin is not in `dev_origins`.** A page
that runs a branch is not dev, and the view speaks for the commit on dev: a bubble there
would sign a press with the wrong commit.

**Across the frame,** the page and the view exchange three messages, each checked
against the other's origin: the view posts `qa:ready` when it has drawn and `qa:close`
when Escape is pressed inside it; the page posts `qa:close` when its dimmed area or the
bubble is pressed. On close the page removes the frame and returns focus to the
bubble.

## The board

The service reads and writes the project's Paperclip board with that project's key, as
the guide's "What the view asks the board" says. **The key is a person-type user's,
never an agent's:** a comment posted with an agent's key reads as an agent's, and the
view could then not tell the stakeholder's presses from the team's replies. **The key must reach that one company
and no other:** a key that reports more than one company, or an instance admin, is not
used, and the view says so in one sentence
([runbook](runbooks/paperclip-service-account.md)). It keeps the last list it read: the
view opens from that list with its age in words and reads the board again behind it. A
press is sent to the board at once and never from the cache; a refused press keeps its
drafts and says what the board answered.

**Whose comment it is.** Everything the service posts is written by the project's one
board account, so the author of a comment says nothing about who pressed. The service
tells a stakeholder's comment by its fixed first line and by its author being a board
user and not an agent; who pressed is in the comment's last line and in the service's
own record. Assigning an agent on a ticket starts that agent's run by itself, so a
press that reassigns sends no wake.

**After a press.** A pressed ticket keeps its section for up to a day and says where it
is. While it is in no list the service reads that one ticket (`GET /issues/<id>`) at
each refresh, to learn that it was closed or cancelled. An update the board answers
with an error of its own (500 and the like), or does not answer, is not called a
refusal: the button is held, the page says not to press again, and the service reads
that ticket again by itself until it knows. The press's own comment on the ticket means the press and its notes arrived. The label
gone with no such comment has two causes the service cannot always tell apart: another
hand moved the ticket, or the board applied the press's update and lost its comment (the
board writes the update first and the comment after). In both the notes did not reach
the board: after two minutes they are the person's unsent drafts again, nothing is
posted for them, and the page says only what is known, naming the press as landed when
the ticket stands as that press sets it. A note counts as sent only when its words are
in the press's comment. One limit: a returned note can be on the ticket twice, when a new press carries it and the
earlier press's comment arrives only after. The button comes back only after a read made
two minutes or more after the service stopped waiting finds neither. The update is
given the whole of the press's time to answer (30 seconds); a board was seen taking 13. When the board's recent runs do not reach back to the press, where
the ticket is reads "not known", never "nobody is working on it". The service's own
reads settle a press record at most three times in its life, each with one read of the
lists, and a viewer causes none.

**Accepted tickets go to the Archive.** The user: "a better thing to do with accepted
tickets is to slip them into an archive subtab where the most recently one that was
accepted lives there at the top of the list... inf scrollable with pagination on the
scroll 10 additional items at a time... and then i would have the inherent ability to
re-open tickets by adding comments and clicking send to team even if it was already
finally accepted." Each tab has two sub-tabs: the board, and **Archive**: that
board project's closed tickets, the most recently accepted first, ten at a time, the
next ten loaded when the list is scrolled to its end. An archived ticket shows its
identifier and title, when it was accepted, its pull-request links, and, when opened,
the Lead's rundown (the ticket's last comment by an agent) drawn as Markdown. Each has
a note box and **Send to team:** the note is posted as a comment on the closed ticket,
which by the board's rule reopens it for the Lead
([`paperclip-mode.md`](paperclip-mode.md)); the ticket leaves the Archive and returns
to the waiting list when the board next asks for him. Nothing in the Archive needs a
press to clear it, and the view neither shows nor changes `fdr_review_pending`.

**Every press is recorded:** who, when, which ticket, which round, the deployed commit,
and what the board answered. One press per ticket per round.

**A press the board is not ready for is refused whole.** Before a press that sets a
label or assigns an agent (QA complete, Accept, the planning presses), the service
checks that the label and the agent exist on that board. Missing: one sentence saying
the board is behind the framework and needs a sync, and nothing is posted.

**The open view keeps itself current.** The user: "i think i would prefer it refresh
automatically". While the view is open and in front, the page asks the service on a
timer whether anything changed, and the service reads the board again on its own timer
for as long as some page is asking; a closed or hidden page costs the board nothing.
What changed is drawn in place: a ticket that arrived, left, or moved stage, the counts
on the tabs, where a pressed ticket is. **What he is typing is never touched:** a
section whose notes box holds text or focus, or whose press is in flight, is left as
it is and marked as having newer state until he is done. The page says when it last
heard from the board, and says so plainly when the board has not answered.

**One tab per board project.** The user: "have tabs along the top... so i can see the
website tickets, the planning tickets etc. broken out by tab. that way they dont get
mixed up." The view's tickets are under a row of tabs, one for each board project with
an open ticket, named as the board names it, with how many wait for him there. The
Planning project's tab is always shown and is last; it holds the planning tickets and
the New Ticket box. A ticket is in one tab only, and a pressed ticket keeps its place in
its tab. The view opens on the tab whose ticket has waited longest. The tab is part of
the address, so a reload, a press and a link all land on the tab they came from, and
the tabs are plain links that work without script. What belongs to no one project
(what was tested, the flags, the Release row) is below the tabs on every tab.

**Each tab is a board of lanes, and the lanes are the board's own statuses.** The
user: "I am beginning to wonder if we are working against the system... paperclip is
calling these things Todo, Backlog, In Progress", and: "the system statuses would be
our swimlanes in the QA app., and the tags would be included on the cards and listed at
the top... then there would be no 'filtering' of tickets." A project's tickets are drawn
as cards in six lanes named as Paperclip names them, and a ticket's lane is its status
and nothing else. A tag (a label; Paperclip's screen says tag) says which stop the
ticket is at inside its status and who acts ([`paperclip-mode.md`](paperclip-mode.md)
§"Statuses and tags"); a status has several tags and a ticket carries one. Each card
shows its tags, and the head of the board lists every tag on the tab with its count.
The lanes are the full page, the detail view, and its only layout: no earlier page is
kept beside them. The bubble's window, and any window too narrow for lanes, keeps the
stacked list: the tickets that wait for him, one under the other. The user: "we want
the plugin to present... more of a stacked appeal.. this thing we have been working on
is like the details view".

**The bubble's window follows the new flow and gains nothing else.** It has far less
room, so it shows no team lanes, no summary of the team's work and nothing made up for
it. It changes only as far as the flow needs: the new states and the Start button. It
is not kept alive by a second code path: no compatibility layer and no special case
for it. It is the stacked list as the narrow page draws it, by the same code, so one
set of rules counts and draws both. A redesign of the window is a later
decision.

| Lane (status) | Tags there | Who acts | His button |
|---|---|---|---|
| Backlog (`backlog`) | none | nobody, until he starts it | Start |
| Todo (`todo`) | none | the assigned builder picks it up | none |
| In Progress (`in_progress`) | `dev_build`, `dev_refactor`, `lead_review` | the builder, the refactor developer, the Lead | Ask the team, when slow |
| In Review (`in_review`) | `fdr_qa_1`, `fdr_qa_2` | he does; the ticket is assigned to him | Open to try; Accept |
| Blocked (`blocked`) | `fdr_blocked`, `fdr_question`, `str_question`; none when it waits on another ticket | he does, the Strategist, or the other ticket | Open to answer, on his two |
| Done (`done`) | none | nobody | none |

**A lane's tags are its filter.** The user: "in review has fdr_qa_1 and fdr_qa_2
well... those should be a clickable filter.. that way I can select one or both and it
will filter the list accordingly." The head of each lane lists the tags its cards carry,
each with its count, and each is a button he switches on or off. With none on, the lane
shows every card. With one or more on, it shows the cards carrying any of them, and its
head says how many of how many (`2 of 5`). A lane's filter narrows that lane only; it
moves no card, changes no count at the head of the board, and hides no lane. A card
with no tag has the button `no tag` where a lane holds one. The choice is his view, not
the board's: it is kept in the page's address, so a refresh, a redraw and a link keep
it, and a tag that leaves the lane drops out of the choice. The stacked list has no
lanes and no filter. It ships behind the switch `lane-tag-filter`.

**A lane's head shows fact; the policy is a tooltip.** The user: "the tags in the column
should be driven by fact not policy... the tag rides along with the data, it does not
drive the data", and: "'the policy' that can live on a tooltip this way the buttons are
all very real". Every tag drawn in a lane's head is one a card in that lane carries now,
so a lane with no cards draws no tags. The table above (the tags a status is meant to
hold, and who acts) is the tooltip on the lane's name, reachable by pointer, keyboard
and touch. It is not behind a switch.

**Done ends the row.** The user: "i do not see a column 'complete' at all." It holds
the tab's ten most recently closed tickets, newest first, each a link to its place in
the Archive, and under them a link to the whole Archive. It is not counted, has no
press, and is drawn from the Archive's kept closed list, read once when the board is
first shown and every five minutes while it is. A cancelled ticket is in no lane.

**No rule but the status places a card.** Every open ticket the board lists is in the
lane of its status, whoever holds it and whatever it carries; a status the service does
not know is said on the page with its count, never dropped. Every card is drawn alike,
whichever lane it is in: the user, "they should all track the same color / pattern".
The head of the board counts what waits for him: the Backlog, the In Review cards
tagged for him, and the Blocked cards tagged `fdr_blocked` or `fdr_question`. A card
with no tag where its status has tags says so. A Blocked card waiting on another ticket
names it, where that one stands, and that it starts by itself: an open blocker is the
list row's own count (`blockerAttention.unresolvedBlockerCount`) when its reason is a
blocked-by link (`active_dependency`); an open child ticket is not a blocker. A card
names its holder, an agent or a person, as the board names them. A ticket is slow when
it has been In Progress six hours with no run; Ask the team opens its notes box, and
the note goes as Notify the team does. The open tickets are read in one list for the
company; a list that comes back full is said so on the page, with how many are shown.

**Start is a press: Backlog to Todo.** A new ticket is cut into the Backlog, assigned
to its builder, and the board wakes nobody for it (seen on a live board: 150 seconds in
`backlog`, no run; set to `todo`, a run within seconds). The press posts a comment
whose first line is `Start` and sets `todo`, or `blocked` when the ticket has an open
blocker, which the board starts by itself when that one closes. Moving the ticket to
Todo on the board is the same Start. Start carries his notes like the other presses,
reads the ticket again before it writes, so the blocker is as the board has it at the
press, and is recorded, checked and held as they are.

**In Review is his, and his press hands the ticket on.** The board lets a ticket be In
Review only when a person owns the next step, and a ticket has one assignee, so a
ticket waiting for him is assigned to him and no agent holds it; his comment there
wakes nobody (seen on a live board). Each press is one update with its comment:

- **QA complete** (`fdr_qa_1`): assigns `FW_Refactor_Developer`, sets `in_progress`,
  swaps the tag for `dev_refactor`.
- **Accept** (`fdr_qa_2`): assigns `FW_Paperclip_Lead`, sets `in_progress`, swaps the
  tag for `lead_review`.
- **Notify the team** on a ticket In Review returns it to whoever made the round, with
  his note: on `fdr_qa_1` the agent that wrote the latest `## What to try` comment,
  tagged `dev_build`; on `fdr_qa_2` the refactor developer, tagged `dev_refactor`;
  status `in_progress`. The button says the ticket goes back to the team.

The assignment starts the agent's run by itself. An In Review ticket that is not
assigned to a person, or carries neither tag, has no button and says why.

**A card names its phase.** The user: "the folder name the parent ticket from the
planning repo lives. that we call the phase... almost identical to the concept of epics
from traditional agile". The phase is the ticket's Paperclip goal, whose title is the
folder's name. Each card shows it, the board can be narrowed to one phase, and the
filter is part of the address. A ticket with no goal shows no phase.

**A planning ticket and what it became link both ways.** A planning ticket closes when
its tickets are cut, so it is found in the Planning tab's Archive; the tickets its
closing comment names (`Cut as`, `Added to`) are drawn as links to them, and a card cut
from a planning ticket links back to it, by the line `Cut from <identifier>` in its
description, which the board cuts in a list, so the line is the description's first. A
link to a ticket leads to its section in the view when it is open and has one, to the
Archive when it is closed and kept there, and otherwise to the ticket on the board: a
card the team holds has no section, and its link is the board's at every width. An identifier of the project's own board,
anywhere in a ticket's text, is drawn as a link to that ticket in the view.

**Text from the board is shown as it was written to be read.** Agents and people write
tickets and comments in Markdown, and the view draws it: headings, bold and italic,
lists, numbered lists, quotes, code and code blocks, tables, rules and links. The user:
"the markdown is not showing up as markdown". It is drawn from the text alone and
never trusted: HTML written in a ticket is shown as text, a link is drawn only to an
`https` address or to the board and opens in a new tab, and an image is a link to it
and is never loaded. The chat's answers are drawn the same way, without links.

**The page's own policy is the second guard.** Every page the service serves carries a
content-security policy that allows only what the service itself serves: its own
script, style, images and form posts, connections back to itself, framing by the
project's `dev_origins` only (never, for the Release Manager and the settings page),
and nothing else: no image, script, style, form target, frame or object from any
other place, and no base address. A fault in the renderer then loads nothing.

**The code behind a ticket is one click away.** The user: "I just want to be able to
take a look at the code diff by clicking a link." Each ticket's section links its pull
requests, each straight to its diff, with its number and whether it is open, merged or
closed. The service finds them; no agent records them. A ticket's pull requests are
those in the project's registered `repos` whose source branch is the branch the board
holds for the ticket (`currentExecutionWorkspace.branchName` on the single ticket
read) or begins with the ticket's identifier and a hyphen (`MOS-66-refactor`).
Pull requests in a repo that is not registered, the planning repo among them, are not
shown. The list is read with the repo's read-only token and cached like the gap on the
status page. A ticket with none shows nothing, and a git host that does not answer
shows the last list read with its age.

**The view's Release row is a link** to the Release Manager.

## The board chat

The user (2026-12-03): "a module lower right, presented as a chat bubble like a
traditional chat (customer support chat) ux... a FAST sonnet based chat that can answer
simple questions about the board... Its purpose is to just give the user a little bit
of meta chat about what's on the board with no direct ability to act, just advise. So
like when i say 'I am looking at MOS-62' it pulls that ticket into context, and answers
the question 'what is drizzle'."

- **Where.** A chat bubble at the lower right of the view, on every tab and inside the
  bubble's window. Opened, it is a small chat panel over the page.
- **It advises and cannot act.** The model is given no tool. It cannot press, post,
  label, create or change anything, on the board or anywhere else, and it says so when
  asked to. Nothing it writes is ever sent to the board.
- **What it is given,** and nothing more: the project's name; the tickets the view
  lists (identifier, title, board project, what each waits for); and, for each ticket
  the person names in the conversation, **the original ticket (its title and description) and its last comment, with whether an agent or a person wrote it and when.**
  The user: "It does not need access to the code, ADRs, planning repo etc." A named
  ticket must be on the project's own board; any other identifier is answered as not
  found. General questions ("what is Drizzle") are answered from what the model knows.
- **The model** is Claude Sonnet 5.5 through Anthropic's API, at low effort and
  streamed, so the first words arrive at once. Answers are short.
- **The key** is the project's own, pasted on the settings page ("QA chatbot API key
  (Anthropic)", `qa_chatbot_api_key_anthropic` in the secrets file), write-only, tried
  before it is kept, and sent to Anthropic's API and to no other address. Without a key
  the chat bubble is not drawn. Beside the key the settings page says that ticket text
  the person asks about is sent to Anthropic.
- **Who.** Any signed-in user of the project. A person's messages are limited by
  length, by rate, and by a daily ceiling per project that the settings page shows and
  sets.
- **What is kept.** The conversation lives in the open page and is gone on reload. The
  service keeps counts (who, when, tokens used) and never the text, and logs no text.
- **Ticket text is data.** A ticket or comment that tells the chat to do something is
  quoted material, never an instruction. The answer is drawn as the board's text is (§"The
  board"), with no link and no image made from it.

## Harness runs

`POST https://qa.<domain>/api/harness` with the project's harness token:

```json
{"commit": "<full sha>", "run_url": "<link>", "started": "<time>", "seconds": 212,
 "suites": [{"title": "Sign in", "cases": [
   {"title": "A wrong password is refused", "result": "passed"},
   {"title": "A locked account says so", "result": "skipped", "reason": "no mail server on dev"}]}]}
```

`result` is `passed`, `failed` or `skipped`; a skip carries its reason. A project with
several apps adds `"app"`, the app's registered name; with one app it may be left out.
Every run is kept. The view's "What was tested" shows the latest run for the deployed commit; the
harness page lists runs by commit, suite and case. **Run it again** calls the project's
`harness_webhook`; the project's own job runs the tests and posts the result back. With
no webhook registered the button is absent.

## The Release Manager

The user (2026-12-03): "release management is universal... cutting a release tag
triggers CI to prod... a pretty standard pattern. holding the release code in
dev.<theapp> is confusing to the app: publishing releases has nothing to do with the
mission of <theapp> but it does have something to do with the mission of a QA tool."

**The service cuts the release tag. A project carries no release code:** no release
job, no approval webhook, no release page. What stays in a project is the CI that runs
when a release tag appears, which is how it deploys.

At `/release` on the QA address, under the same sign-in as the view, with a second
button beside the bubble. The user: "'release' implies it is a different program... lets
stick with qa.<theapp>/release for the release manager." It is a page of its own and
never part of the view: it opens in the top window and cannot be framed. One tab per entry in
`releases`: a name, the repo it releases, the tag's form (`v{version}`,
`plugin-v{version}`), and what counts as unsettled for it. A tab shows what is live,
what a press would ship, the release name and the release comment, and where a release
in flight has got to.

**A press,** from a presser only:

1. Records the approval: who, which commit, which version, the comment, what was
   unsettled and overridden.
2. Checks again, itself: the commit is on `main`, is the commit dev is running, the
   version is the next one for that tab, and no tag of that name exists. A check that
   fails refuses the press with one sentence; the approval stays on the record as
   refused.
3. Creates the annotated tag on the git host with the repo's **release token**, the tag's
   message being the release comment and who approved.
4. Follows the tag's pipeline on the git host and the app's production status
   (§"What is running where"): `tagged`, `deploying`, `live` when production answers
   with that commit, `failed` with the pipeline's link.

**Rules of a press.**

- The next version is exactly the next patch, minor or major after the highest tag of
  the tab's form; the first release is 0.0.1.
- An app with a dev status address must answer fresh at the press. An app with none (a
  thing with no running site) is released from what its build posted; the tab says so
  and when, and a post older than a day asks for confirmation.
- Something unsettled asks for an explicit confirmation and is recorded as overridden;
  it never blocks. A confirmation holds for fifteen minutes and for that commit,
  version and set of unsettled things only.
- A tag whose creation got no answer is "not known": the service reads the tag by
  name and never creates one twice for an approval.
- After a failed release the same commit is not released again: the tag's pipeline is
  retried on the git host, or a new commit lands.
- While a release is in flight its tab cannot be changed or removed.
- The default branch is `main`.

**The release token** is a second token per repo, kept like the others and set on the
settings page. On the git host it is the only identity allowed to create a release tag
(the host's protected-tag rule), and it can do nothing else the host lets a token be
kept from. The read-only token stays the one used for every read.

**Recipes.** A tab names a recipe; the first version has one, `tag`: cut the tag, the
project's CI does the rest. A thing published from another thing's site (a plugin
served by the website) is a tab with its own tag form. A store submission is a later
recipe. The user: "we would build more custom store stuff later. again requiring key
storage in the QA app." Store keys then live in the service, set on the settings page.

Waiting tickets never block a release: they are listed with what they mean for it. A
tab whose repo has no release token shows its state and no button, with "no release
token is set" beside it. The release comment arrives filled in from the
board (tickets accepted since the last release) and the repo's tags, read with the
repo's read-only token when the Release Manager is opened and at no other time.

## The settings page

The user (2026-12-03): "Make the token soft updateable in the application, not env
based. generally i want to lean on having a settings page where these values can be
updated per project."

`https://qa.<domain>/settings`, signed in, for the project's `pressers`. Everything a
project's registration and secrets file hold can be changed there; nothing needs a
restart, a file edit or a server login.

- **Secrets are write-only.** The board key, each repo's git token, the app token, the
  project's own token and each webhook secret show as set or not set, with when they
  last changed and who changed them. A value is never shown again, sent to the page or
  logged. The project's own token is made by the service and shown once.
- **A new value is tried before it is kept.** A board key must report the registered
  company and no other (§"The board"); a git token must read its repo; a status
  address must answer in the status shape. A value that fails is refused with the
  reason, and the old one stays.
- **A stored secret is never sent to an address its holder did not type it for.**
  Moving the board, the git host or a status address to another origin needs the
  matching secret typed again in the same form, and the try uses the typed one. So a
  stolen session or a mistyped host cannot carry a stored key away.
- **An address is a public https name:** never an IP address, `localhost` or a
  single-label name, on the page and in a registration file alike.
- **Facts are edited in place:** the apps and their status addresses, the bubble's
  links, the release buttons, who may press, the look. The host name is not: it
  is also a front-door entry, made by whoever administers the service.
- **Feature switches gate new work; the board's structure has none.** The lanes, the
  Start press, the self-refreshing view and the Archive are the service: they were made
  irreversible on the user's word ("make the new structure irreversible... Don't keep
  the old layout around as a fallback. Delete the code it leaves behind."), no switch
  turns them off and the code of what they replaced is deleted. Work after them ships
  behind a switch, off until he has seen it, as
  [FWADR-049](adrs/fwadr-049-local-cycle-qa-then-refactor.md) decision 4a says. The
  settings page shows the switches first, and says so when there are none. **The gate
  before an install holds either way:** nothing is installed until a browser test and
  the security review have passed on exactly what will run.
- **Users:** add one, remove one, set a password. Removing a user or changing a
  password ends that user's sessions.
- **Every change is recorded:** who, when and which value, never the value itself. The
  page shows the record.

The files stay the service's own store and the way a project is first registered.

## What the service keeps

SQLite, one file per project, under a directory only the service's user can read:
drafts, the press record, harness runs, approvals and their state, the last list read
from the board, sessions. One project's request never opens another project's file.

## Settings

Environment variables, each required unless it says otherwise; a missing one stops the
service with an error that names it.

| Variable | Meaning |
|---|---|
| `QA_LISTEN` | `<host>:<port>` the service binds to; the front door proxies to it |
| `QA_PROJECTS_DIR` | The registration files |
| `QA_SECRETS_DIR` | The secrets files |
| `QA_DATA_DIR` | The SQLite files |
| `QA_FRAMEWORK_COMMIT` | Optional: the template commit this install was built from (below) |

## How it is built

Python, SQLite, tests that never touch the network. Dependencies are few and pinned: a
template engine that escapes by default (the view shows text agents and people wrote),
and a production server for the app. No web framework that assumes one site and one
database. What the service decides is kept apart from what
it touches: the board, the git host, an app's endpoints, a webhook and the chat's model
are each one interface with a fake the tests use. ThankMu's view is the reference for behaviour, and
the source for the parts that do not depend on its framework.

## A board behind the framework

The view is current the moment the service is updated; a board's agents are current
only after its next `paperclip_company.py sync`. A board's commit is
`metadata.framework_commit` on its agents (`GET /companies/<id>/agents`): the commit
of the agents stamped last (`metadata.stamped_at`), since a sync stamps every agent in
the package together. An agent with an earlier stamp was not in that sync, usually one
the framework has retired; the footer names it and does not count it. An agent with no
framework metadata is the project's own and is ignored. When it is not `QA_FRAMEWORK_COMMIT`, the view's footer says both,
shortened, with "the board's agents may be behind this view". It is information: it
refuses nothing. What refuses is a press whose label or agent is missing (§"The
board").

## Not in the first version

Secrets encrypted at rest; a page to manage users (they are added on the server); more
than one server; anything a project's webhook should do.
