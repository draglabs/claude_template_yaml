"""W-J12: the "team" round. Two of the lanes' buttons had no place to post a note, because their tickets wait in no round of his: Ask the
team on a slow In Progress card, and Open to answer on a Blocked card tagged fdr_blocked or fdr_question that is not the Strategist's
planning ticket (that one has its section in Planning). Each now opens a
section of its own (a panel at wide width): the notes box, Save note and Notify the team, no press. The note goes by Notify the team's
own path, one comment; the service writes no label and no status. On the board a person's comment on a ticket with an assigned agent
wakes that agent: that is the whole mechanism.

Decides only: no request, no file, no clock.

- **Which tickets** (`kind_of`, `candidates`): from the kept open list (W-J4, lanes.kept_of) and the runs as last read, never a read per
  ticket. A ticket with a section of its own (waiting in a round, a planning ticket) has no team round; the rest of that rule (a pressed
  section) is the view's (view.team_rounds). Every other ticket keeps its card as it was.
- **The post's fresh read** (`moved_on_board`): the one ticket read before the comment is written. Whatever moved since the page (closed,
  waiting for him in a round, no longer asking him, no longer In Progress) is said, and nothing is posted.
- **What he is asked** (`asked_of`): the last comment an agent wrote, read when the Open to answer panel is opened (one ticket's
  comments, under the one-ticket floor) and kept; drawn from what is kept.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Collection, Mapping, Optional, Sequence, Tuple

from . import archive, comments, lanes, lanes_page, planning, tabs as tab_rules
from .times import parse_time
from .waiting import label_names

ROUND = "team"
ROUND_WORDS = "team round"
ASK, ANSWER = "ask", "answer"
# The rounds that make a ticket wait for him in a section of its own (W-J22: In Review by its tag, the Backlog), as the post's fresh read
# names them.
WAITING_LABELS = (("fdr_qa_2", "In Review (fdr_qa_2)"), ("fdr_qa_1", "In Review (fdr_qa_1)"))
BACKLOG_WORDS = "the Backlog"

# Where a team round's draft is shown once its ticket has no team round: with the notes on tickets no longer waiting (deleted there,
# never sent from there). A closed ticket's is under it in the Archive, a waiting ticket's under it in its round.
NOTES_PLACE = "under Notes on tickets that are no longer waiting, in the Planning tab, where it can be deleted"
LATER = " What you typed is kept as your draft: in this panel while the ticket has it, and after that " + NOTES_PLACE + "."
CLOSED_NOW = ("%s is %s on the board now, so nothing was sent: a note on a closed ticket could reopen it. What you typed is kept as your "
              "draft: once this page has read the board again it is under the ticket in the Archive, or, where the Archive does not list "
              "it, " + NOTES_PLACE + ".")
WAITS_NOW = ("%s now waits for you in %s on the board, so nothing was sent to the team here. What you typed is kept as your draft, and is "
             "shown under the ticket there once this page has read the board again.")
NO_LONGER_ASKS = ("%s no longer asks for your answer on the board (it is not Blocked with fdr_blocked or fdr_question), so nothing was sent."
                  + LATER)
LANE_NOW = "%s is no longer In Progress on the board: it is in %s now, so nothing was sent." + LATER
# Ask the team: its status is not the one this page read (QA of the build: in_review with its builder still on it is the same lane).
STATUS_NOW = "%s is no longer %s on the board: its status is %s now, so nothing was sent." + LATER
# Said of a ticket the kept lists no longer give a team round, from what they hold: no board call. What follows says where his note is,
# when he has one (DRAFT_KEPT, or DRAFT_THERE where the ticket has a section that shows it).
NOT_OPEN_NOW = "%s is not among the open tickets as this service last read them, so nothing was sent."
IN_A_ROUND_NOW = "%s now waits for you in %s, so nothing was sent to the team here."
NOT_ASKING_NOW = "%s is no longer a ticket the team is asked about here (it is in %s now), so nothing was sent."
DRAFT_KEPT = " What you typed is kept as your draft, " + NOTES_PLACE + "."
DRAFT_CLOSED = " What you typed is kept as your draft: under the ticket in the Archive when it is listed there, else " + NOTES_PLACE + "."
DRAFT_THERE = " What you typed is kept as your draft, under the ticket there."

# What the panel says of each kind, above the notes box.
SAYS = {ASK: ("It has been In Progress a long time with no run seen on it. Notify the team posts your note as one comment on it, which "
              "wakes the agent that holds it; nothing else on the ticket is changed."),
        ANSWER: ("It waits for your answer. Notify the team posts your note as one comment on it, which wakes the agent that holds it; the "
                 "label is not changed by this page.")}
# W-J17: the same, for a ticket whose kept row SAYS nobody holds it (lanes.nobody_holds): a comment wakes nobody. A row that does not say
# is taken as held, as the Archive takes it.
UNHELD_SAYS = {ASK: ("It has been In Progress a long time with no run seen on it. Nobody holds this ticket, so Notify the team posts your "
                     "note as one comment on it and nobody is woken; nothing else on the ticket is changed."),
               ANSWER: ("It waits for your answer. Nobody holds this ticket, so Notify the team posts your note as one comment on it and "
                        "nobody is woken; the label is not changed by this page.")}
# After a send whose own fresh read of the ticket says nobody holds it.
NOBODY_WOKEN = archive.NOBODY_WOKEN + "."
LINE = "Needs your answer"
# Under the notes on tickets no longer waiting: a team round's note is not sent from there (it could reach a closed ticket and reopen it).
NOT_SENT_HERE = ("A note to the team is sent only from the ticket's own section, while it asks; here it can be deleted. Where the ticket "
                 "waits for you again, it is under it there.")
# What he is asked (the last comment an agent wrote), as the panel says it.
ASKED_BEING_READ = "What the team asks is being read from the board."
ASKED_NONE = "No agent has commented on this ticket among its newest %d comments." % archive.RUNDOWN_COMMENTS
ASKED_FAILED = "What the team asks could not be read just now: %s. Your note can still be written and sent below."


@dataclass(frozen=True)
class TeamTicket:
    """A ticket of the kept open list in the team round, as its section is drawn and its post is located."""
    id: str
    identifier: str
    title: str
    tab: str
    kind: str                       # ASK or ANSWER
    holder: str = ""
    status: str = ""                # as the kept open list has it: what an Ask the team post's fresh read must still find
    round: str = ROUND
    summary: str = ""
    unheld: bool = False            # W-J17: the row it was read from said nobody holds it (lanes.nobody_holds)

    @property
    def says(self) -> str:
        """What the panel says of it, above the notes box."""
        return (UNHELD_SAYS if self.unheld else SAYS)[self.kind]


def kind_of(ticket: lanes.OpenTicket, runs: Any, read_at: float) -> Optional[str]:
    """ANSWER: it is Blocked, tagged fdr_blocked or fdr_question (W-J22), and is not the Strategist's planning ticket, which has its
    own section in Planning (ruled 2026-12-11: every other ticket he must answer gets the team round, in the Planning tab too); ASK: it
    is In Progress and slow (lanes_page.is_slow, as its card says Slow); None for every other ticket."""
    if lanes_page.doing_of(ticket.lane, ticket.labels) == "answer":
        planned = ticket.tab == tab_rules.PLANNING_TAB and planning.is_planning(ticket.labels, ticket.holder)
        return None if planned else ANSWER
    if ticket.lane == lanes.IN_PROGRESS and lanes_page.is_slow(ticket, lanes_page.runs_of(runs, ticket.id), read_at)[0]:
        return ASK
    return None


def candidates(kept: Optional[lanes.Kept], runs: Any, read_at: Optional[float], sectioned: Collection[str],
               unheld: Collection[str] = ()) -> Tuple[TeamTicket, ...]:
    """The tickets of the kept open list that would have a team round, in the list's order: no ticket in `sectioned` (the ids with a waiting
    or planning section). A pressed section is decided over by the view (view.team_rounds). `unheld` (W-J17): the ids whose row said
    nobody holds them (store.load_unheld)."""
    if kept is None:
        return ()
    at = read_at if read_at is not None else 0.0
    found = []
    for one in kept.tickets:
        kind = kind_of(one, runs, at) if one.id not in sectioned else None
        if kind:
            found.append(TeamTicket(id=one.id, identifier=one.identifier, title=one.title, tab=one.tab, kind=kind, holder=one.holder, status=one.status,
                                    unheld=one.id in unheld))
    return tuple(found)


def moved_on_board(kind: str, row: Mapping[str, Any], identifier: str, *, planning_project_id: str, agents: Mapping[str, str],
                   was: str = "") -> str:
    """What the post's fresh read of the ticket says moved since the page, in one sentence; "" when it still asks what the page asked.
    `agents`: agent id -> name, for whose it is. `was`: the status the kept open list has for it (TeamTicket.status): an Ask the team
    note goes only while the board still says that status, whoever holds the ticket (the lane rule reads the status only for `blocked`,
    so a ticket set to in_review with its builder still on it is the same lane and would be posted to)."""
    status = row.get("status")
    if not isinstance(status, str) or status not in lanes.OPEN_STATUSES:
        return CLOSED_NOW % (identifier, status if isinstance(status, str) and status else "not known")
    labels = set(label_names(row))
    for label, words in WAITING_LABELS:
        if label in labels and status == lanes.IN_REVIEW:
            return WAITS_NOW % (identifier, words)
    if status == lanes.BACKLOG:
        return WAITS_NOW % (identifier, BACKLOG_WORDS)
    assignee = row.get("assigneeAgentId")
    holder = agents.get(assignee, "") if isinstance(assignee, str) else ""
    if planning_project_id and row.get("projectId") == planning_project_id and planning.is_planning(labels, holder):
        return WAITS_NOW % (identifier, "Planning")
    if kind == ANSWER:
        return "" if lanes_page.doing_of(status, tuple(labels)) == "answer" else NO_LONGER_ASKS % identifier
    if status != lanes.IN_PROGRESS:
        return LANE_NOW % (identifier, lanes_page.LANE_NAMES[status])
    return STATUS_NOW % (identifier, _words(was), _words(status)) if was and status != was else ""


def _words(status: str) -> str:
    return status.replace("_", " ")


def where_now(ticket_id: str, identifier: str, waiting: Sequence[Tuple[str, str, str]], kept: Optional[lanes.Kept],
              drafted: bool) -> Tuple[str, str]:
    """For a post naming the team round of a ticket the kept lists no longer give one: (where they have it now, in one sentence, from
    what is kept: no board call; the identifier they know it by, "" when neither holds it). `waiting`: (ticket id, identifier, the
    words of the round it waits in) of today's sections; `drafted`: he has a note on it kept as a draft (what he typed, or saved before)."""
    for one, named, words in waiting:
        if one == ticket_id:
            return IN_A_ROUND_NOW % (named, words) + (DRAFT_THERE if drafted else ""), named
    ticket = next((one for one in (kept.tickets if kept else ()) if one.id == ticket_id), None)
    if ticket is None:
        return NOT_OPEN_NOW % (identifier or "That ticket") + (DRAFT_CLOSED if drafted else ""), ""
    return NOT_ASKING_NOW % (ticket.identifier, lanes_page.LANE_NAMES.get(ticket.lane, ticket.lane)) + (DRAFT_KEPT if drafted else ""), ticket.identifier


def last_by_agent(listed: Sequence[Any]) -> Optional[Mapping[str, Any]]:
    """The newest live comment an agent wrote among those read, or None."""
    live = [one for one in listed if isinstance(one, Mapping) and not one.get("deletedAt") and isinstance(one.get("body"), str)
            and comments.author_kind(one) == "agent"]
    return comments.newest(live)


def asked_of(kept: Any, agents_by_id: Mapping[str, str]) -> Mapping[str, Any]:
    """What the Open to answer panel shows of what he is asked, from what is kept (store.TeamRead or None): not read yet; read (the text,
    who wrote it, when; or that no agent has commented); or why the latest read failed."""
    if kept is None or kept.tried_at is None:
        return {"state": "unread", "sentence": ASKED_BEING_READ}
    if kept.problem:
        return {"state": "failed", "sentence": ASKED_FAILED % kept.problem.rstrip(". ")}
    if not kept.text:
        return {"state": "none", "sentence": ASKED_NONE}
    name = agents_by_id.get(kept.author, "") if kept.author else ""
    return {"state": "read", "text": kept.text, "by": lanes_page.display_name(name) if name else "an agent",
            "when": _when(kept.written_at)}


def _when(at: Optional[float]) -> str:
    from .view import when_words
    return when_words(at) if at is not None else "at a time the board did not give"


def kept_comment(found: Optional[Mapping[str, Any]], secrets: Sequence[Optional[str]]) -> Tuple[str, str, Optional[float]]:
    """(the text as kept: every secret of the project out, then cut as the Archive's rundown is; the author agent's id; when it was
    written) of the comment found; ("", "", None) for none."""
    if found is None:
        return "", "", None
    author = found.get("authorAgentId")
    return (archive.kept_text(found["body"].strip(), secrets), author if isinstance(author, str) else "",
            parse_time(found.get("createdAt")))
