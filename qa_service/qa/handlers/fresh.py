"""The open view keeps itself current (W-H7): the page's poll and the part of the view it draws again.

Both are signed-in GETs on the session and answer from what the service keeps: neither calls the board or the git host in its request.
Signed out, each answers 401 with `{"signed_in": false}`, never the redirect to the sign-in page a `fetch` would follow. Neither settles a
held press or says a sentence that is said once: that is the open's and the section poll's to do.
"""
import json
from typing import Any, Dict

from .. import fresh, lanes, pages, view
from ..web import Request, Response
from . import archive as archive_handlers, lanes_part, section

SIGNED_OUT: Dict[str, Any] = {"signed_in": False}


def board_page(request: Request, tab: str) -> Dict[str, Any]:
    """The view's value as this person would have it drawn now, from what is kept: what the page, the poll and the fragment share."""
    project = request.project
    return view.build(project.registration, project.store.load_list(), project.store.load_statuses(), request.now,
                      request.app.framework_commit, section.viewer_for(request), held=section.held_pulls(project), tab=tab,
                      framed=bool(request.frame_suffix), archive_tabs=archive_handlers.tabs_for(request, section.snapshot(request), archive_handlers.asked_tab(request)),
                      sub=archive_handlers.sub_of(request), lanes_in=lanes_part.lanes_in(request))


def version_of(request: Request, page: Dict[str, Any]) -> str:
    """The version the page, the poll and the fragment share: the lanes' kept read is part of it (W-J4)."""
    kept, phase = lanes.kept_of(request.project), phase_id(page)
    part = lanes.version_part(kept, phase)
    # W-J7: what the cards say they were cut from, only when one says it (a page with none has the version it had)
    shown = {one.id for one in kept.tickets if not phase or one.goal == phase} if kept is not None else set()
    cut = view.cut_from_of(request.store.load_cut_from(), request.project.registration.board.ticket_prefix)
    cut = tuple(sorted((ticket, identifier) for ticket, identifier in cut.items() if ticket in shown))
    return fresh.version(page, (part, cut) if cut else part)


def phase_id(page: Dict[str, Any]) -> str:
    """W-J6: the phase the page is narrowed to (a kept goal's id), or ""."""
    return (page.get("phase") or {}).get("id", "")


def page_part(request: Request, page: Dict[str, Any]) -> Dict[str, Any]:
    """What the page draws for the refresh (the `refresh` value of view.html): the numbers its script uses, the version it was drawn at,
    and when the board was last heard from."""
    kept = request.store.load_list()
    words, _ = fresh.heard(kept.read_at if kept else None, kept.problem if kept else "", kept.tried_at if kept else None, request.now)
    return {"config": json.dumps(fresh.config(request.app.services.page_periods), sort_keys=True), "version": version_of(request, page), "ages": fresh.ages(request.now),
            "heard": words, "phase": phase_id(page)}


def version(request: Request) -> Response:
    """The poll: the version of what the view would draw for this person, its ages period, when the board was last heard from and
    whether its latest read went well. A poll that finds the board due has it read behind the request, once a period per project."""
    if not request.user:
        return Response.json(SIGNED_OUT, 401)
    page = board_page(request, "")
    kept = request.store.load_list()
    words, ok = fresh.heard(kept.read_at if kept else None, kept.problem if kept else "", kept.tried_at if kept else None, request.now)
    request.app.refresher.on_poll(request.project)
    # `read`: the board head's "Read N ago.", which the page re-words with every answer (W-H7 fix 3)
    return Response.json(dict({"version": version_of(request, page), "ages": fresh.ages(request.now), "heard": words, "board_ok": ok,
                               "read": page["waiting"].get("age", ""), "signed_in": True}, **archive_handlers.poll(request, page)))


def board(request: Request) -> Response:
    """The board part of the view (its head, the tab row, every tab's panel), drawn by the page's own templates, with the version it
    is of. The tab asked for is only looked up among the page's own, as the page does."""
    if not request.user:
        return Response.json(SIGNED_OUT, 401)
    page = board_page(request, request.query.get("tab", ""))
    return Response.html(pages.render_for(request, "_board_fragment.html", page=page, csrf=request.session.csrf,
                                          version=version_of(request, page), ages=fresh.ages(request.now), phase=phase_id(page)))
