"""What the note, notify and press handlers share: who may act, which section a post is for, and how it is answered.

An answer is one sentence shown in the section the post was made in: the section's own HTML where script runs, a
redirect back to that section where it does not. A refusal of the person (not a presser) is the one 403.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, replace
from typing import Dict, List, Optional, Sequence, Tuple

from .. import archive, archive_page, comments, fresh, lanes, pages, phases, presses, pressed as pressed_module, pulls, tabs, team, view
from ..answer import Deadline
from ..board import Board, issue_url
from ..services import BOARD_TIMEOUT_S
from ..waiting import Snapshot, Ticket, snapshot_of
from ..web import Request, Response
from ..wellformed import is_ticket_name

# A request that cannot get a ticket's lock in this long says so, rather than holding a server thread for the press budget.
LOCK_WAIT_S = 5
BUSY = "Another press of this ticket is in progress. Nothing was sent. Try again in a moment."
IN_PLACE_HEADER = "HTTP_X_QA_BLOCK"
NOT_A_PRESSER = "Only a person this project names as a presser can write notes or press. Nothing was done."
LEFT_THE_LIST = "That ticket is not in the list this page was drawn from. Nothing was done. Reload to see where it got to."


def gate(request: Request) -> Optional[Response]:
    """Only a signed-in username in the registration's `pressers`. Anyone else is refused whatever they send."""
    if request.user is None or request.user not in request.project.registration.pressers:
        return Response.html(pages.render_for(request, "error.html", project="QA", heading="Forbidden", detail=NOT_A_PRESSER), 403)
    return None


def snapshot(request: Request) -> Optional[Snapshot]:
    kept = request.store.load_list()
    found = snapshot_of(kept.body if kept else None)
    return None if found is None or found.refusal else found


@dataclass(frozen=True)
class PressedHead:
    """A pressed ticket that has left the lists: what its section is drawn from."""
    id: str
    identifier: str


ROUNDS = ("1", "2", view.PLANNING_ROUND)


def rounds(request: Request) -> Tuple[str, ...]:
    """The rounds a post may name: the Archive's too (W-H11), Start's (W-J1) and the team round (W-J12)."""
    return ROUNDS + (archive.ROUND, presses.START_ROUND, team.ROUND)
# How many drafts one user may hold for tickets no list held and the board has not confirmed.
MAX_UNVERIFIED_DRAFTS = 50
TOO_MANY_UNVERIFIED = ("You already hold %d notes on tickets this page could not confirm, so this one was not saved. "
                       "What you typed is still in the box: copy it before you reload. Send or delete some of the others first.")
SAVED_AS_DRAFT = " What you typed is saved as a draft, and is shown to you under the ticket or under the notes on tickets that are no longer waiting."


def locate(found: Optional[Snapshot], ticket_id: str, round_: str, store=None, user: Optional[str] = None,
           teamed: Sequence[team.TeamTicket] = ()):
    """(kind, ticket) of the section a post names: a waiting ticket in the round it is in, a planning ticket, the
    New Ticket box, a team round's ticket (W-J12: `teamed`, view.team_rounds), or, given the store, a ticket this service pressed
    that has left the lists ("pressed"); None when none holds it. A post naming the team round is that round's or none: a draft of it
    is never sent from a section the ticket no longer has (it could reach a closed ticket and reopen it)."""
    if found is None:
        return None
    if not ticket_id:
        return ("new", None) if round_ == view.NEW_ROUND else None
    if round_ == team.ROUND:
        return next((("team", one) for one in teamed if one.id == ticket_id), None)
    for ticket in found.tickets:
        if ticket.id == ticket_id and ticket.round == round_:
            return "waiting", ticket
    for one in found.planning:
        if one.id == ticket_id and round_ == view.PLANNING_ROUND:
            return "planning", one
    live = store.live_press(ticket_id, round_) if store is not None else None
    if live is not None and live.state in pressed_module.STANDING and live.identifier:
        return "pressed", PressedHead(live.ticket, live.identifier)
    mine = store.drafts_for(user, ticket_id, round_) if store is not None and user else []
    if mine:
        return "orphan", PressedHead(ticket_id, mine[0].identifier)          # shown nowhere else: his drafts still have a place
    return None


def located(request: Request, ticket_id: str, round_: str):
    """`locate` for a post that names its round, in the list the service keeps."""
    found = snapshot(request)
    teamed = view.team_rounds(found, viewer_for(request)) if round_ == team.ROUND else ()
    return locate(found, ticket_id, round_, request.store, request.user, teamed)


def key_for(kind: str, ticket) -> str:
    if kind == "orphan":
        return view.ORPHANS_KEY
    if kind == "archive":
        return archive.key_of(ticket.identifier)
    return view.NEW_KEY if kind == "new" else view.key_of(ticket.identifier)


def identifier_of(request: Request, raw: str) -> str:
    """The identifier a form names for a ticket, only when it is one of this board's tickets; else ""."""
    text = (raw or "").strip()
    return text if is_ticket_name(text, request.project.registration.board.ticket_prefix) else ""     # the one shape (ASCII digits)


def left_the_list(request: Request, ticket_id: str, round_: str) -> str:
    """A post for a ticket no list and no press record holds. Nothing is sent, and what was typed in the note box is kept
    as a draft, never dropped."""
    body = request.form.get("note", "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if round_ == team.ROUND and ticket_id and request.user:
        return _team_left(request, ticket_id, body)
    if not (body and ticket_id and round_ in rounds(request) and request.user):
        return LEFT_THE_LIST
    if request.store.count_unverified(request.user) >= MAX_UNVERIFIED_DRAFTS:
        return TOO_MANY_UNVERIFIED % MAX_UNVERIFIED_DRAFTS
    too_long = typed_note(request, ticket_id, round_, identifier_of(request, request.form.get("identifier", "")), verified=False)
    return too_long or LEFT_THE_LIST.replace("Nothing was done.", "Nothing was sent.") + SAVED_AS_DRAFT


def _team_left(request: Request, ticket_id: str, body: str) -> str:
    """W-J12: a post naming the team round of a ticket the kept lists no longer give one (it left the open list, waits in a round now, or
    is no longer one of the two kinds; or the post was forged). Answered from what is kept, with no board call; what was typed is kept
    as a draft first (as a ticket the board confirmed when the kept lists hold it, else as one not confirmed, bounded as any)."""
    found = snapshot(request)
    waiting = [(one.id, one.identifier, view.ROUND_WORDS.get(one.round, "round " + one.round)) for one in found.tickets] if found else []
    waiting += [(one.id, one.identifier, "Planning") for one in found.planning] if found else []
    asked = identifier_of(request, request.form.get("identifier", ""))
    had = bool(request.store.drafts_for(request.user, ticket_id, team.ROUND))
    _, known = team.where_now(ticket_id, asked, waiting, lanes.kept_of(request.project), False)
    if body:
        if not known and request.store.count_unverified(request.user) >= MAX_UNVERIFIED_DRAFTS:
            return TOO_MANY_UNVERIFIED % MAX_UNVERIFIED_DRAFTS
        too_long = typed_note(request, ticket_id, team.ROUND, known or asked, verified=bool(known))
        if too_long:
            return too_long
    said, _ = team.where_now(ticket_id, asked, waiting, lanes.kept_of(request.project), bool(body) or had)
    return said


def forget_ids(request: Request) -> None:
    """The board refused an update over an id it may no longer know: drop the label and agent ids kept from it, and the
    time the labels were asked, so the next press looks them up and the next refresh asks for the labels again."""
    kept = request.store.load_list()
    found = snapshot(request)
    if found is not None and kept is not None and kept.read_at is not None:
        request.store.save_list(kept.read_at, replace(found, labels={}, labels_at=0.0, agents={}).to_json())


def hold_stale_claims(request: Request) -> None:
    """W-J20: before a presser's draw, a claim no request can still be sending (older than the longest a press or a note holds one) is
    held, as the open holds every claim: its drafts are drawn as may have been sent, with Send again and Discard, from this draw on.
    The poll applies it too before it reads the store's revision (handlers/fresh.poll_answer): a remembered version never hides it."""
    if request.user and request.user in request.project.registration.pressers:
        request.store.hold_stale_claims(request.now, presses.STALE_INFLIGHT_S)


def viewer_for(request: Request, said: Optional[Dict[str, str]] = None) -> view.Viewer:
    registration = request.project.registration
    mine = request.user in registration.pressers
    pressed: Dict[Tuple[str, str], Tuple[int, object]] = {}
    newest: Dict[Tuple[str, str], object] = {}
    rows = sorted(request.store.all_presses(), key=lambda row: row.id)
    for one in rows:
        newest[(one.ticket, one.round)] = one
        count, live = pressed.get((one.ticket, one.round), (0, None))
        pressed[(one.ticket, one.round)] = (count + (one.state in ("done", "unconfirmed", "superseded")),
                                            one if one.state != "superseded" else live)
    kept = request.store.load_archive()
    listed = archive.Kept.from_json(kept.body if kept else None)
    archived = frozenset(one.id for one in listed.entries) if listed else frozenset()
    hold_stale_claims(request)
    kept_open = lanes.kept_of(request.project)
    return view.Viewer(
        no_person=frozenset(one.id for one in kept_open.tickets if one.lane == lanes.IN_REVIEW and not one.person) if kept_open else frozenset(),
        team=team_candidates(request),
        archived=archived,
        user=request.user or "", may_press=mine,
        drafts=request.store.drafts_of(request.user) if mine and request.user else (),
        presses=pressed, posted=request.store.posted_all(), said=said or {}, now=request.now, runs=request.store.load_board_runs(),
        given_back={key: one for key, one in newest.items() if one.state == "superseded" and one.given_back_at is not None and one.unsent_at is None},
        # An earlier stay's press whose comment was found after it was said not to have reached the ticket stays said (taken back, for
        # its day) after a newer press of the round, unless that press has such a sentence of its own.
        unsent={**{one.ticket: one for one in rows if one.state == "superseded" and presses.reached_after_all(one)},
                **{one.ticket: one for one in sorted(newest.values(), key=lambda row: row.unsent_at or 0.0)
                   if (one.state == "superseded" and one.unsent_at is not None)
                   or (one.state == "done" and (one.unsent_at is not None or presses.note_kept(one)))}})


def team_candidates(request: Request) -> Tuple[team.TeamTicket, ...]:
    """W-J12: the tickets of the kept open list that would have a team round (team.candidates), from what is kept: no board call."""
    found = snapshot(request)
    if found is None:
        return ()
    project = request.project
    row = project.store.load_open()
    runs_row = project.store.load_board_runs()
    runs = pressed_module.RunsRead.from_json(runs_row.body) if runs_row is not None and runs_row.body else None
    sectioned = {one.id for one in found.tickets} | {one.id for one in found.planning}
    return team.candidates(lanes.kept_of(project), runs, row.read_at if row is not None else None, sectioned, project.store.load_unheld())


def held_pulls(project) -> pulls.Held:
    """The pull requests and branches the store keeps, as the pure rules read them."""
    lists = {repo: (found, row.read_at) for repo, row in project.store.load_pulls().items()
             if row.read_at is not None and (found := pulls.from_json(row.body)) is not None}
    # A board branch that redaction or the cut changed is left out: it is never compared for equality.
    return pulls.Held(lists, {ticket: row.branch for ticket, row in project.store.load_branches().items() if row.branch and not row.branch_cut})


def answer(request: Request, key: str, sentence: str) -> Response:
    """The sentence, shown in the place of the button. With script: that one section's HTML. Without: back to it.
    A section the list no longer holds is answered at the top of the page."""
    sections = view.all_acts(snapshot(request), viewer_for(request), request.project.registration)
    sections.update(archive_acts(request, key))
    target = key if key in sections else view.TOP_KEY
    where = tab_of_answer(request, sections, target)
    phase = phase_of(request, request.form.get(phases.PARAM, ""))       # W-J6: he lands on the board he pressed from
    if request.environ.get(IN_PLACE_HEADER) == "1":
        # A draft kept from a ticket no list holds is marked as such (W-H7 fix 3): the page says so in the section it came from.
        return Response.html(pages.render_for(request, "_acts.html", acts=dict(sections[target], said=sentence,
                                                                                draft_saved=sentence.endswith(SAVED_AS_DRAFT)),
                                              csrf=request.session.csrf, phase=phase))
    request.store.put_result(request.session_token, target, sentence, request.now)
    return Response.redirect(tabs.address(where, bool(request.frame_suffix), "acts-" + target, sub=sub_of_answer(request, sections, target),
                                          phase=phase))


def phase_of(request: Request, asked) -> str:
    """W-J6: the filter a request carries (its address, or a form's hidden field) when it is a kept goal of this project's; else "".
    What a block of notes and buttons drawn outside the page (a press's answer, a section drawn again) and a no-script answer's address
    carry: never the asked value itself."""
    return phases.chosen(asked, lanes.kept_of(request.project))


def archive_acts(request: Request, key: str) -> Dict[str, Dict]:
    """The block of an archived ticket (W-H11), by its key, when the kept Archive holds it; else nothing."""
    if not key.startswith(archive.KEY_PREFIX):
        return {}
    kept = request.store.load_archive()
    listed = archive.Kept.from_json(kept.body if kept else None)
    entry = next((one for one in listed.entries if one.key == key), None) if listed else None
    if entry is None and request.environ.get(IN_PLACE_HEADER) == "1":
        # A post for an archived ticket whose block is on the page: a read made since (a note sent reopens the ticket, and the list is
        # read again at once) may no longer list it, and the answer is still that block, drawn from the ticket as the post found it.
        held = getattr(request, "archive_entry", None)
        entry = held if held is not None and held.key == key else None
    if entry is None:
        return {}
    located = getattr(request, "archive_entry", None)
    if located is not None and located.id == entry.id:
        entry = replace(entry, assignee=located.assignee)       # W-J15: who holds it, as the send's own fresh read said (read_holder)
    found = snapshot(request)
    names, planning = archive_page.names_of(found, listed)
    things = archive_page.Held(kept, {}, request.store.archive_sent())
    return {key: archive_page.acts_for(entry, archive.tab_of(entry, names, planning), viewer_for(request), request.project.registration, things)}


def sub_of_answer(request: Request, sections, target: str) -> str:
    """The sub-tab a no-script answer goes back to: the Archive for an archived ticket's block; at the top of the page, the one the form
    came from."""
    if sections[target].get("sub"):
        return sections[target]["sub"]
    if target == view.TOP_KEY:
        return archive.sub_of(request.form.get(archive.SUB))
    return ""


def tab_of_answer(request: Request, sections, target: str) -> str:
    """The tab a no-script answer goes back to. An answer that is in a section goes to the tab that holds that section, as this
    service knows it: the sentence is kept for that section and is drawn only there. Only an answer at the top of the page (no
    section) goes where the form came from, when this page has that tab. "" opens the default. Nothing posted is ever echoed:
    the address is built from our own id."""
    ids = view.tab_ids(sections)
    if target != view.TOP_KEY:
        mine = tabs.chosen(sections[target].get("tab", ""), ids, "")
        if mine:
            return mine
    return tabs.chosen(request.form.get("tab", ""), ids, "")


# One press at a time per ticket, from the fresh read to the record: the service is one process.
_LOCKS: Dict[Tuple[str, str], threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def ticket_lock(request: Request, ticket_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault((request.project.registration.project, ticket_id), threading.Lock())


def typed_note(request: Request, ticket_id: str, round_: str, identifier: str = "", verified: bool = True):
    """What is typed in the section's note box, kept as a draft before anything else is done, so no press or refusal
    loses it. Returns a sentence when it cannot be kept (too long), else None."""
    body = request.form.get("note", "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not body:
        return None
    if len(body) > comments.MAX_NOTE:
        return "That note is %d characters and the most is %d. Nothing was sent or saved." % (len(body), comments.MAX_NOTE)
    request.typed_draft = None          # W-J17: the draft this request made of it, if it made one (notes.notify's claim may take it back)
    if body not in [one.body for one in request.store.drafts_for(request.user, ticket_id, round_) if not one.held]:
        # the same words saved already are not sent twice
        draft_id, made = request.store.keep_draft(request.user, ticket_id, round_, body, request.now, identifier, verified)
        request.typed_draft = draft_id if made else None
    return None


def ticket_url(request: Request, identifier: str) -> str:
    board = request.project.registration.board
    return issue_url(board.base_url, board.ticket_prefix, identifier)


def commits(request: Request) -> List[Tuple[str, Optional[str]]]:
    return view.commits_of(request.project.registration, request.store.load_statuses())


def ticket_floor_s(request: Request) -> float:
    """One ticket's floor (W-J8): a held or given-back press's ticket is read for at most once in this long, whoever asks."""
    return fresh.ticket_floor_s(request.app.services.page_periods)


def board_for_press(request: Request) -> Board:
    services = request.app.services
    return services.board_for(request.project, Deadline(presses.PRESS_BUDGET_S, services.monotonic))


def board_for_reread(request: Request) -> Board:
    """The board for the one read a press makes after its update got no answer: the press's time went to the update, so the
    read has its own, the time any read is given."""
    services = request.app.services
    return services.board_for(request.project, Deadline(BOARD_TIMEOUT_S, services.monotonic))


def with_names(request: Request, board: Board, found: Snapshot, labels: Tuple[str, ...], agents: Tuple[str, ...],
               project: str = "") -> Snapshot:
    """The kept list with any label, agent or project this press needs that it does not hold: asked of the board once,
    and kept with the list. A name still missing after that is the board's to fix (presses.behind)."""
    wanted_labels = tuple(name for name in labels if name and name not in found.labels)
    wanted_agents = tuple(name for name in agents if name and name not in found.agents)
    need_project = bool(project) and not found.planning_project_id
    if not (wanted_labels or wanted_agents or need_project):
        return found
    changes = {}
    if wanted_labels:
        asked = board.labels()
        if asked.ok:
            changes["labels"] = dict(found.labels, **{n: asked.value[n] for n in wanted_labels if n in asked.value})
    if wanted_agents:
        asked = board.agents()
        if asked.ok:
            ids = {}
            for row in asked.value:
                if isinstance(row.get("name"), str) and isinstance(row.get("id"), str) and row["name"].strip() and row["id"].strip():
                    ids.setdefault(row["name"].strip(), row["id"].strip())
            changes["agents"] = dict(found.agents, **ids)
    if need_project:
        asked = board.projects()
        if asked.ok:
            wanted = next((pid for pid, name in asked.value.items() if name == project), "")
            if wanted:
                changes["planning_project_id"] = wanted
                changes["projects"] = dict(found.projects, **asked.value)
    if not changes:
        return found
    updated = replace(found, **changes)
    kept = request.store.load_list()
    if kept is not None and kept.read_at is not None:
        request.store.save_list(kept.read_at, updated.to_json())
    return updated


TAGS_UNREAD = ("Nothing was sent: the board's tags could not be read, so it could not be confirmed that it still has %s (%s). Try again "
               "in a moment; nothing is lost.")


def with_tag_confirmed(request: Request, board: Board, found: Snapshot, name: str, on_ticket: bool) -> Tuple[Snapshot, str]:
    """W-J22: the tag a press puts on a ticket, confirmed with the board before the write: (the kept list with the board's own id of it
    now, or without it when the board no longer has the tag, so the press is refused naming it; ""), or (the list as kept, why) when
    the board's tags could not be read. An id kept from an earlier read may be of a tag removed since, and an update naming it could
    hand the ticket on without its tag. Not asked when the ticket itself carries the tag (`on_ticket`: its own fresh read names the id)
    or the press adds none. One call."""
    if not name or on_ticket:
        return found, ""
    asked = board.labels()
    if not asked.ok:
        return found, TAGS_UNREAD % (name, asked.what_is_known)
    labels = {key: value for key, value in found.labels.items() if key != name}
    if name in asked.value:
        labels[name] = asked.value[name]
    if labels == dict(found.labels):
        return found, ""
    updated = replace(found, labels=labels)
    kept = request.store.load_list()
    if kept is not None and kept.read_at is not None:
        request.store.save_list(kept.read_at, updated.to_json())
    return updated, ""


NOT_CONFIRMED = ("Nothing was sent: this page could not confirm that %s is one of this project's tickets (%s). "
                 "Your notes are safe here.")


def confirm_ticket(request: Request, board: Board, ticket_id: str) -> Tuple[Optional[str], str]:
    identifier, said, _ = confirm_ticket_row(request, board, ticket_id)
    return identifier, said


def confirm_ticket_row(request: Request, board: Board, ticket_id: str) -> Tuple[Optional[str], str, Dict]:
    """(the board's identifier, "") when the board returns the ticket and it is this project's, else (None, a sentence).
    The service never writes to a ticket it has not itself read from this project's board and found to be this project's:
    its identifier carries the registration's ticket prefix and, when the row names a company, it is the registration's."""
    read = board.issue(ticket_id)
    if not read.ok:
        return None, NOT_CONFIRMED % ("that ticket", "the board did not return it"), {}
    row = read.value
    identifier = identifier_of(request, row.get("identifier") if isinstance(row.get("identifier"), str) else "")
    company = row.get("companyId")
    if not identifier:
        return None, NOT_CONFIRMED % ("that ticket", "it is not one of this board's ticket numbers"), row
    if isinstance(company, str) and company != request.project.registration.board.company:
        return None, NOT_CONFIRMED % (identifier, "it is in another company"), row
    return identifier, "", row
