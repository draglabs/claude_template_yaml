"""The Archive (W-H11): its part of the view, the next ten, a rundown opened, and where a note on an archived
ticket goes. Every GET here answers from what is kept and never calls the board in its request: a read it needs is queued behind it.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Dict, Optional, Tuple

from .. import archive, archive_page, pages, tabs, view
from ..waiting import Snapshot
from ..web import Request, Response
from . import lanes_part, section

SIGNED_OUT: Dict[str, Any] = {"signed_in": False}


def sub_of(request: Request) -> str:
    """The sub-tab the address asks for."""
    return archive.sub_of(request.query.get(archive.SUB))


def held(project) -> archive_page.Held:
    store = project.store
    return archive_page.Held(store.load_archive(), store.archive_rundowns(), store.archive_sent())


def tabs_for(request: Request, snapshot: Optional[Snapshot], asked: str = "") -> Dict[str, str]:
    """The tabs the kept Archive adds to the row (a project with nothing waiting). `asked` is the tab an
    open Archive's address names: a board project the board has named (in the kept list's names) has its tab even before its Archive is
    read, so the address lands on its own Archive. Anything else asked adds nothing."""
    found = archive_page.extra_tabs(snapshot, archive_page.Held(request.store.load_archive()))
    if snapshot is not None:
        for ident, label in tabs.asked_project(asked, snapshot.projects, snapshot.planning_project_id).items():
            found.setdefault(ident, label)
    return found


def asked_tab(request: Request) -> str:
    """The tab an address asks for when it opens the Archive; "" otherwise."""
    return request.query.get("tab", "") if sub_of(request) == archive.SUB_ARCHIVE else ""


def read_behind(request: Request) -> None:
    """The Archive's step, behind the request: it reads the list only when that is due, and the rundowns a person opened."""
    request.app.refresher.read_behind(request.project, ("archive",))


def board_shown(request: Request, boards: bool) -> None:
    """W-J19: a board is shown (the page, or its poll, without an Archive open): its Complete lane is drawn from the Archive's kept list,
    so the Archive's step is behind it when the list is due by the same test (archive.due): one floor and one read whichever is shown.
    Only when the page draws boards (view.build: a waiting list is kept): with none there is no lane to read for, and the open that
    reads the board in its request (Refresher.read_first) is not kept waiting on the read lock by a closed read."""
    if boards and archive.due(request.store.load_archive(), request.now):
        read_behind(request)


def view_part(request: Request, page: Dict[str, Any], sub: str, said: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """What the view draws of the Archive: the sub-tab row, and the open Archive of the tab on view. A
    ticket asked open (`open`, without script) whose rundown is not kept for it as listed now is read behind the page."""
    tab = page["tab"]
    framed = bool(request.frame_suffix)
    phase = (page.get("phase") or {}).get("id", "")         # W-J6: the board's filter, kept in the Archive's own addresses
    found = {"subtabs": archive_page.subtabs(tab, sub, framed, phase), "open": sub == archive.SUB_ARCHIVE, "section": None, "config": archive.config(request.app.services.page_periods)}
    if sub != archive.SUB_ARCHIVE:
        board_shown(request, "boards" in page)
        return found
    things = held(request.project)
    opened = request.query.get("open", "")
    entry = next((one for one in archive_page.entries_of(section.snapshot(request), things, tab) if one.identifier == opened), None)
    kept = things.rundowns.get(entry.id) if entry is not None else None
    if entry is not None and archive_page.rundown_wanted(archive_page.rundown_state(entry, kept), kept, request.now):
        request.store.ask_rundown(entry.id, request.now)
        things = held(request.project)
    read_behind(request)
    label = next((one["label"] for one in page["tabs"] if one["id"] == tab), "")
    found["section"] = archive_page.part(request.project.registration, section.snapshot(request), things, section.viewer_for(request, said),
                                         section.held_pulls(request.project), request.now, tab, label, framed,
                                         archive.shown_count(request.query.get("shown")), opened if entry is not None else "", phase)
    return found


def _page(request: Request, tab: str) -> Dict[str, Any]:
    project = request.project
    snapshot = section.snapshot(request)
    return view.build(project.registration, project.store.load_list(), project.store.load_statuses(), request.now,
                      request.app.framework_commit, section.viewer_for(request), held=section.held_pulls(project), tab=tab,
                      framed=bool(request.frame_suffix), archive_tabs=tabs_for(request, snapshot, tab), sub=archive.SUB_ARCHIVE,
                      lanes_in=lanes_part.lanes_in(request))


def _not_a_number(request: Request, detail: str) -> Response:
    return Response.html(pages.render_for(request, "error.html", project="QA", heading="Bad Request", detail=detail + " Nothing was shown."), 400)


def refused_number(request: Request, sub: str) -> Optional[Response]:
    """The view's refusal of an Archive `shown` that is not a number it reads (archive.shown_count); None when there is none to refuse."""
    if sub == archive.SUB_ARCHIVE and archive.shown_count(request.query.get("shown")) is None:
        return _not_a_number(request, archive.SHOWN_REFUSED)
    return None


def _not_found(request: Request) -> Response:
    return Response.html(pages.render_for(request, "error.html", project="QA", heading="Not Found", detail="There is no such part of the Archive."), 404)


def items(request: Request) -> Response:
    """`GET /archive/items?tab=<id>`: the open Archive of a tab (its first ten), drawn as the page draws it; with `after=<key>` (the
    last one the page holds) and `count` (how many it holds), the ten after it and the end of the list. The tab is looked up among the
    page's own; anything else is "no such part"."""
    if not request.user:
        return Response.json(SIGNED_OUT, 401)
    asked = request.query.get("tab", "")
    page = _page(request, asked)
    if page["tab"] != asked:
        return _not_found(request)
    framed = bool(request.frame_suffix)
    phase = section.phase_of(request, request.query.get("phase", ""))
    if "after" not in request.query:
        read_behind(request)
        label = next((one["label"] for one in page["tabs"] if one["id"] == asked), "")
        part = archive_page.part(request.project.registration, section.snapshot(request), held(request.project), section.viewer_for(request),
                                 section.held_pulls(request.project), request.now, asked, label, framed, archive.PAGE, "", phase)
        return Response.html(pages.render_for(request, "_archive.html", part=part, csrf=request.session.csrf, phase=phase))
    loaded = archive.held_count(request.query.get("count"))
    if loaded is None:
        return _not_a_number(request, archive.COUNT_REFUSED)
    found = archive_page.more(request.project.registration, section.snapshot(request), held(request.project), section.viewer_for(request),
                              section.held_pulls(request.project), request.now, asked, request.query.get("after", ""), loaded, framed, phase)
    return Response.html(pages.render_for(request, "_archive_more.html", part=found, csrf=request.session.csrf, phase=phase))


def rundown(request: Request) -> Response:
    """`GET /archive/rundown?ticket=<id>`: an archived ticket's rundown, when it was opened. The id must be one the kept Archive of THIS
    project holds. Kept for the ticket as listed now: drawn. Otherwise it is asked for (once: an ask already waiting is not asked
    again) and read behind this request, one read of the ticket's comments, and the answer says it is being read. A read that failed
    less than archive.RUNDOWN_RETRY_S ago is not asked for again: the answer says why it failed."""
    if not request.user:
        return Response.json(SIGNED_OUT, 401)
    things = held(request.project)
    listed = things.listed
    entry = listed.find(request.query.get("ticket", "")) if listed else None
    if entry is None:
        return _not_found(request)
    kept = things.rundowns.get(entry.id)
    state = archive_page.rundown_state(entry, kept)
    if archive_page.rundown_wanted(state, kept, request.now):
        request.store.ask_rundown(entry.id, request.now)
        read_behind(request)
        state = {"state": "reading", "text": "", "problem": ""}
    elif state["state"] == "reading":
        read_behind(request)
    return Response.html(pages.render_for(request, "_archive_rundown.html", r=state, script=True, href=""))


def locate(request: Request, ticket_id: str, round_: str) -> Optional[Tuple[str, Any]]:
    """A note posted for the Archive's round on a ticket the kept Archive of this project holds: ("archive", its head)."""
    if round_ != archive.ROUND or not ticket_id:
        return None
    kept = request.store.load_archive()
    listed = archive.Kept.from_json(kept.body if kept else None)
    entry = listed.find(ticket_id) if listed else None
    if entry is None:
        return None
    request.archive_entry = entry          # its block is answered from this, whatever a read made during the post keeps (section.archive_acts)
    return ("archive", section.PressedHead(entry.id, entry.identifier))


def read_holder(request: Request, row: Dict[str, Any]) -> bool:
    """The ticket a note is being sent on was read fresh and is still closed: whether that read says nobody holds it. Its block in the
    answer is drawn with what this read said of the holder, not what the kept list did (section.archive_acts)."""
    holder = archive.holder_of(row)
    entry = getattr(request, "archive_entry", None)
    if entry is not None and holder is not None:
        request.archive_entry = replace(entry, assignee=holder)
    return holder == ""


def reopened(request: Request, ticket_id: str, identifier: str) -> bool:
    """W-J21: a note just went on a closed ticket an agent holds, which a person's comment reopens (the board's rule): one fresh read of
    it says whether it did. True only when that read gives THIS ticket (confirmed as every single read is: this board's number, this
    company; and the identifier the note went on) with a status other than closed; a read that fails, or answers anything else, says
    nothing. The note has gone, so the read has a read's own time (section.board_for_reread), not a press's."""
    confirmed, _, row = section.confirm_ticket_row(request, section.board_for_reread(request), ticket_id)
    status = row.get("status")
    return confirmed is not None and confirmed == identifier and isinstance(status, str) and bool(status) and status != archive.CLOSED


def entry_of(request: Request, ticket_id: str) -> Optional[archive.Entry]:
    kept = request.store.load_archive()
    listed = archive.Kept.from_json(kept.body if kept else None)
    return listed.find(ticket_id) if listed else None


def sent(request: Request, ticket_id: str) -> None:
    """A note went from the Archive: who and when, on this closing of the ticket, and the list is read again behind the answer (it may
    have reopened the ticket)."""
    entry = entry_of(request, ticket_id)
    if entry is not None:
        request.store.record_archive_sent(entry.id, entry.completed_at or entry.updated_at, request.user, request.now)
    request.store.ask_archive(request.now)
    read_behind(request)


def poll(request: Request, boards: bool) -> Dict[str, Any]:
    """What the open view's poll adds for an open Archive (`tab` and `sub=archive` in its address): the print of that tab's first ten,
    so the page draws them again when it moves. The list is read behind it when it is due (the step decides). Nothing otherwise: a
    board's poll has the list read when it is due (W-J19, board_shown). `boards`: whether the view built for this request draws boards
    (W-J20: the poll's memo keeps it, handlers/fresh.poll_answer)."""
    if sub_of(request) != archive.SUB_ARCHIVE:
        board_shown(request, boards)
        return {}
    read_behind(request)
    tab = request.query.get("tab", "")
    things = held(request.project)
    mine = archive_page.entries_of(section.snapshot(request), things, tab)
    return {"archive": archive.first_print(mine, archive_page.sent_marks(mine, things))}
