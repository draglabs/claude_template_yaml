"""W-J12: what an Open to answer ticket asks him (the last comment an agent wrote on it), read when its panel is opened: by the panel's
own fetch (`GET /view/asked?key=<section key>`, with script) or by the page drawn with the card open (`card=`, without). One read of
that ticket's comments, begun at most once in the one-ticket floor (fresh.TICKET_FLOOR_S) whoever asks, and kept: inside the floor the
answer is what is kept. Only the open card's panel is drawn with it (a page holds one ticket's comment at most, view.build); drawing the
board, the poll and the fragment read nothing. Ask the team's panel makes no such read; a key that is not an Open to answer ticket's
section makes none and is "no such section"."""
from typing import Any, Dict, List, Optional

from .. import archive, pages, team, view
from ..answer import Deadline
from ..board import api_base
from ..services import BOARD_TIMEOUT_S
from ..web import Request, Response
from . import section

SIGNED_OUT: Dict[str, Any] = {"signed_in": False}


def answer_tickets(request: Request) -> List[team.TeamTicket]:
    """The Open to answer tickets among this page's own team rounds: those asking him now."""
    return [one for one in view.team_rounds(section.snapshot(request), section.viewer_for(request)) if one.kind == team.ANSWER]


def answer_ticket(request: Request, key: str = "", identifier: str = "") -> Optional[team.TeamTicket]:
    """The Open to answer ticket whose section the key (or the identifier) names, among this page's own team rounds; None otherwise."""
    if not (isinstance(key, str) and key) and not (isinstance(identifier, str) and identifier):
        return None
    for one in answer_tickets(request):
        if (key and view.key_of(one.identifier) == key) or (identifier and one.identifier == identifier):
            return one
    return None


def read_asked(request: Request, ticket: team.TeamTicket) -> None:
    """Reads the ticket's newest comments, when no read of them was begun within the one-ticket floor, and keeps the last an agent
    wrote (redacted and cut as the Archive's rundown), or why the read failed. What was kept of a ticket that no longer asks him is
    dropped with it: the store holds the comments of those asking now, no more."""
    store, services = request.store, request.app.services
    if not store.claim_team_read(ticket.id, request.now, section.ticket_floor_s(request)):
        return
    store.keep_team_reads_of({one.id for one in answer_tickets(request)})
    board = services.board_for(request.project, Deadline(BOARD_TIMEOUT_S, services.monotonic))
    answer = board.comments(ticket.id, archive.RUNDOWN_COMMENTS)
    ended = request.app.clock()
    if not answer.ok:
        store.keep_team_read(ticket.id, ended, None, "", None, answer.problem or "the comments could not be read")
        return
    text, author, written = team.kept_comment(team.last_by_agent(answer.value), request.project.secrets.all_values())
    store.keep_team_read(ticket.id, ended, text, author, written, "")


def asked_state(request: Request, ticket: team.TeamTicket) -> Dict[str, Any]:
    found = section.snapshot(request)
    agents = {agent_id: name for name, agent_id in (found.agents if found else {}).items()}
    return team.asked_of(request.store.team_reads().get(ticket.id), agents)


def asked(request: Request) -> Response:
    """`GET /view/asked?key=<section key>`: the panel's fetch when an Open to answer card is opened. Signed out (another project's session
    included: a session is its project's): 401 JSON, as the page's other fetches. Not an Open to answer ticket of this page: 404, no read."""
    if not request.user:
        return Response.json(SIGNED_OUT, 401)
    ticket = answer_ticket(request, key=request.query.get("key", ""))
    if ticket is None:
        return Response.html(pages.render_for(request, "error.html", project="QA", heading="Not Found", detail="There is no such section."), 404)
    read_asked(request, ticket)
    board = request.project.registration.board
    return Response.html(pages.render_for(request, "_team_asked.html", key=view.key_of(ticket.identifier), asked=asked_state(request, ticket),
                                          board_base=api_base(board.base_url), ticket_prefix=board.ticket_prefix))
