"""The open view keeps itself current (W-H7): the page's poll and the part of the view it draws again.

Both are signed-in GETs on the session and answer from what the service keeps: neither calls the board or the git host in its request.
Signed out, each answers 401 with `{"signed_in": false}`, never the redirect to the sign-in page a `fetch` would follow. Neither settles a
held press or says a sentence that is said once: that is the open's and the section poll's to do.
"""
import json
from typing import Any, Dict

from .. import fresh, lane_filter, lanes, pages, phases, version_memo, view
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
    found = {"config": json.dumps(fresh.config(request.app.services.page_periods), sort_keys=True), "version": version_of(request, page),
             "ages": fresh.ages(request.now), "heard": words, "phase": phase_id(page)}
    if "tag_filter" in page:
        found["tags"] = page["tag_filter"]          # W-J23: the lanes' filter drawn, which the page's own asks carry
    return found


def version(request: Request) -> Response:
    """The poll: the version of what the view would draw for this person, its ages period, when the board was last heard from and
    whether its latest read went well. A poll that finds the board due has it read behind the request, once a period per project. The
    version is remembered (W-J20, poll_answer): the view is built only when something it is drawn from moved."""
    if not request.user:
        return Response.json(SIGNED_OUT, 401)
    answer = poll_answer(request)
    kept = request.store.load_list()
    words, ok = fresh.heard(kept.read_at if kept else None, kept.problem if kept else "", kept.tried_at if kept else None, request.now)
    request.app.refresher.on_poll(request.project)
    # `read`: the board head's "Read N ago.", which the page re-words with every answer (W-H7 fix 3)
    read = view.read_words(kept.read_at, request.now) if answer.listed and kept is not None and kept.read_at is not None else ""
    return Response.json(dict({"version": answer.version, "ages": fresh.ages(request.now), "heard": words, "board_ok": ok,
                               "read": read, "signed_in": True}, **archive_handlers.poll(request, answer.boards)))


def built_answer(request: Request) -> version_memo.Answer:
    """What the poll needs of the view, built: the view as this person would have it drawn now, and its version. The tab an open
    Archive's address names is the build's too, as it is the page's (W-J21: narrowed, the tab row has that tab by it): no other tab
    asked for is part of a version, and it is in the memo's key."""
    page = board_page(request, archive_handlers.asked_tab(request))
    return version_memo.Answer(version_of(request, page), page["waiting"].get("state") == "list", "boards" in page)


def _memo_key(request: Request):
    """Everything the poll's build reads that the store does not hold (version_memo): the person, framed or not, the sub-tab, the tab an
    open Archive names (archive handlers.asked_tab), the phase as the address gives it, the deployed framework commit, and the lanes'
    filter as the build reads it (W-J23, _tags_key)."""
    return (request.user, bool(request.frame_suffix), archive_handlers.sub_of(request), archive_handlers.asked_tab(request),
            request.query.get(phases.PARAM, ""), request.app.framework_commit, _tags_key(request))


def _tags_key(request: Request) -> str:
    """W-J23: the choice the address asks, read and written again (lane_filter.parse, encode: all the build reads of `tags=`), never the
    address's own text: one choice is one key however it is spelled, text that names no choice is the plain poll's key, and no key is
    longer than a choice read (lane_filter.MAX_ASKED). "" where no filter is drawn (the switch off, the bubble's window): the parameter
    is ignored there. An address without the parameter (every poll of a page with no choice) does not ask the switch."""
    if not request.query.get(lane_filter.PARAM):
        return ""
    asked = lanes_part.tags_asked(request)
    return lane_filter.encode(lane_filter.parse(asked)) if asked else ""


def poll_answer(request: Request) -> version_memo.Answer:
    """The poll's answer from the memo when it holds one for this request (version_memo), else built, and kept when nothing it was
    drawn from moved during the build and the clock is not at a turn."""
    project, store, memo = request.project, request.store, request.app.version_memo
    name, registration = project.registration.project, project.registration
    section.hold_stale_claims(request)          # the one write a build makes (viewer_for), made first: the revision read sees it
    revision = store.revision()
    # The key after the revision: it reads the store too (W-J23: the filter's switch), and a switch changed after this read moves the
    # revision, so what a build under the key then finds is not kept.
    key = _memo_key(request)
    found = memo.find(name, key, registration, revision, request.now)
    if found is not None and not version_memo.checking():
        return found
    built = built_answer(request)
    if found is not None and found != built:
        raise AssertionError("the poll's remembered answer %r is not the one built now %r" % (found, built))
    if found is None:
        # Kept only when what it was built from is the revision read before the build (nothing written during it), and the clock is not
        # at a turn; a kept read with no time of its own is drawn as of the clock (never so in what this service writes): not kept.
        after = store.revision()
        presses, runs, timeless = store.memo_inputs()
        turns = view.clock_turns(presses, runs)
        between = version_memo.window(turns, request.now) if turns is not None else None
        if after == revision and between is not None and not timeless:
            memo.keep(name, key, registration, revision, between, built)
    return built


def board(request: Request) -> Response:
    """The board part of the view (its head, the tab row, every tab's panel), drawn by the page's own templates, with the version it
    is of. The tab asked for is only looked up among the page's own, as the page does."""
    if not request.user:
        return Response.json(SIGNED_OUT, 401)
    page = board_page(request, request.query.get("tab", ""))
    return Response.html(pages.render_for(request, "_board_fragment.html", page=page, csrf=request.session.csrf,
                                          version=version_of(request, page), ages=fresh.ages(request.now), phase=phase_id(page)))
