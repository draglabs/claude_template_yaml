# The six-lane board: what the drawing shows

For W-J5's builder. The drawing is [`board-six-lanes.html`](board-six-lanes.html): one
static page, made-up data (a film company, tickets `WEB-..`), 1440 wide, no script. The
user approved it on 2026-12-10 ("the new scrum style board is ready"). The rules are in
[`qa-service.md`](../../../dev_framework/qa-service.md) §"The board"; where the two
disagree the spec wins. The drawing sets direction and the builder holds the override
(FWADR-039): deviate where a real constraint makes it wrong and record one line.

## From top to bottom

1. **The page's top bar,** as today: the view's name, the project, the deployed commit,
   when it last heard from the board, and the links (What is running where, Harness
   runs, Settings).
2. **The tabs,** as today: one per board project with its count of tickets waiting for
   him, Planning last. Under them the two sub-tabs, **Board** and **Archive**. The
   Archive carries no count: counting it would read the closed list on every refresh.
3. **The board's head.** One large number, what waits for him on this tab, then the
   words "waiting for you" and one sentence that splits it by lane in the lanes' order:
   "on Website: 2 to start, 1 to answer, 3 to try, 1 to accept." A press still settling
   is said in the same sentence and is not in the number. On the right of the head, the
   **New ticket** button (it leads to the Planning tab's New Ticket box).
4. **The six lanes,** side by side in one row: Not started, Blocked, In progress, QA, In
   review, Acceptance.
5. **One line under the lanes** saying how a lane is filled (a label names who must
   act, so the two team lanes have none).
6. **What belongs to no project,** below the lanes on every tab, as today: the Release
   row (a link to the Release Manager), what was tested, the flags.
7. **The board chat's button,** lower right, as today.

## A lane

- **Head,** a rounded box, the same for every lane: a small line saying whose it is
  ("Yours", "Yours, or another ticket", "The team builds", "The team reviews"); the
  lane's number (1 to 6) and name; its count of cards on the right.
- **Under the head, one line saying what fills it:** "Label `fdr_start` until you press
  Start"; "Labels `fdr_blocked` `fdr_question` wait for you. No label: a blocker link to
  another ticket"; "No label: a builder is working on it"; "Label `fdr_qa_1`"; "No
  label: the Refactor Developer is working on it"; "Label `fdr_qa_2` then `lead_review`
  once accepted". Label names are in the monospace face in a thin outlined chip.
- **The cards,** one under the other, the longest-waiting first.
- **A closing line** in small type where it helps: "Nothing here is built until you
  press Start."; "One waits for your answer. The others wait for another ticket and
  start by themselves."; "Code review and clean-up after your QA. Each comes to
  Acceptance next."
- Six equal columns that share the row and may wrap text; no horizontal scroll at 1100
  wide and above. An empty lane keeps its place and head and says it is empty.

## A card

Every card is the same white rounded box with the same thin border, in every lane: the
user, "they should all track the same color / pattern". No lane colours a card. Parts,
in order:

1. **First row:** the identifier (monospace, a link), then small chips in words where
   one applies: "New on the board", "Needs your answer", "Longest wait", "Second time
   in QA", "Slow", "Accepted", "Not counted", and the phase.
2. **The title.**
3. **One or two lines of what matters now,** in the lane's terms: where it came from
   ("Landed today, 09:10, cut by the Strategist from PLN-13. 3 acceptance criteria.");
   what to try (the first line of the builder's rundown); who asks what; "You declared
   QA complete at 10:34."
4. **For a card waiting on a ticket:** an inner box, "Waits for WEB-44", where that
   one stands ("In progress, the Parallel Developer is building"), and "Starts by
   itself when that closes."
5. **For a card the team holds:** a round monogram of the agent (PD, RD, LD), the
   agent's name with what it is doing ("Parallel Developer, building"), and since when
   with how long. A stopped or slow one says so in words there ("no run for 9 h").
6. **Last row:** on the left how long it has waited ("waiting 5 h"; "at least" where
   the spec says so); on the right the one button: **Start**, **Open to answer**,
   **Open to try**, **Accept**, **Ask the team**. A held press replaces the button with
   a dashed box: "Accept sent 40 s ago, settling", and the card says "The board has not
   answered yet. Do not press again."

Marks are words, never colour alone. The one accent colour is for links and the main
button; a card that needs him is not tinted.

## An open card

The drawing does not show one; this is the Template Developer's ruling.

- A card's button (Open to try, Open to answer) and its identifier open **the ticket's
  section as it is today** (the rundown, the review, the pull requests, his notes, the
  presses, held and settled presses) in a panel over the board, on the right, the lanes
  still visible behind it. Nothing in the section changes.
- One card is open at a time; opening another asks nothing and moves the panel, unless
  the open one holds unsent typed text, which is kept as a draft as today.
- The open ticket is part of the address, so a reload and a link land on it. Esc and a
  Close button close it and return focus to the card.
- A click on the board outside the panel closes it as Esc does: the draft is kept and focus goes to the card it was opened from. If the click landed on another card's button or link, the panel closes and that control acts, so one click reaches a covered card's neighbour and nothing is lost. A click that starts inside the panel and ends outside (selecting text) does not close it. Ruled 2026-12-10 after QA found the panel covers the right-hand lanes; if the cover proves too much in use, the next step is a panel that opens on the side away from the opened card's lane.
- **Start** and **Accept** on a card press from the card, without opening it, when he
  has no note to send; the open panel has the same presses with the notes box.
- In the stacked list (the bubble's window, narrow windows) nothing opens over
  anything: the section is in the page, as today.

## Colours and type, as far as "alike" needs

Page ground `#EDEFF2`; cards and heads white with a `#D3D8DF` border, radius 8 px; text
`#12161C`, secondary `#3F4651`; links and the main button `#173EA8` / `#1D4ED8`. The
page's existing faces and sizes are kept; the drawing's faces are not a requirement.
