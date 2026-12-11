"""The signed-in page: the kept list at once, the board and the apps read again behind it."""
from typing import Optional

from ..answer import Deadline

from .. import chat, chat_flow, pages, presses as presses_rules, settle, view
from . import archive as archive_handlers, fresh as fresh_handlers, harness as harness_runs, lanes_part, presses as press_handlers, section, \
    team as team_handlers
from ..web import Request, Response


def get(request: Request) -> Response:
    if not request.user:
        return Response.redirect("/signin" + request.frame_suffix)
    app, project = request.app, request.project
    _settle_on_open(request)
    app.refresher.on_open(project, with_git=False, with_pulls=True)       # the git host is read behind this page, never in its request
    kept = project.store.load_list()
    _read_asked(request, request.query.get("card", ""))
    said = project.store.take_results(request.session_token, request.now)       # what a press without script came back with
    said.update(_told_on_open(request))
    sub = archive_handlers.sub_of(request)          # W-H11: the Archive sub-tab
    refused = archive_handlers.refused_number(request, sub)
    if refused is not None:
        return refused
    page = view.build(project.registration, kept, project.store.load_statuses(), request.now, app.framework_commit,
                      section.viewer_for(request, said), held=section.held_pulls(project),
                      tab=request.query.get("tab", ""), framed=bool(request.frame_suffix),
                      archive_tabs=archive_handlers.tabs_for(request, section.snapshot(request), archive_handlers.asked_tab(request)), sub=sub,
                      lanes_in=lanes_part.lanes_in(request, request.query.get("card", "")), **harness_runs.parts_for_view(request, said))
    refresh = fresh_handlers.page_part(request, page)       # W-H7: the page keeps itself current
    page["archive"] = archive_handlers.view_part(request, page, sub, said)
    return Response.html(pages.render_for(request, "view.html", nav=True, project=project.registration.project, user=request.user,
                                      host=request.host, csrf=request.session.csrf, page=page, chat=_chat(project), refresh=refresh,
                                      phase=refresh["phase"]))


def _read_asked(request: Request, card: str) -> None:
    """W-J12: the page drawn with an Open to answer card open (`card=`, the panel without script, a reload, a link) reads what it asks him,
    under the one-ticket floor, before it is drawn. Any other card, or none, reads nothing."""
    ticket = team_handlers.answer_ticket(request, identifier=card) if card else None
    if ticket is not None:
        team_handlers.read_asked(request, ticket)


def _chat(project):
    """The board chat's part of the page (W-H5): None, and nothing drawn, unless the project has a chat key."""
    if not chat_flow.drawn(project):
        return None
    return {"max_message": chat.MAX_MESSAGE_CHARS, "max_turns": chat.MAX_TURNS}


def _told_on_open(request: Request) -> dict:
    """The page drawn after a held press of this person's settled (here, or by a read since) says how it ended once, as the script's
    poll does: the ordinary result, with the notes that went with it. Only to the person who pressed, and only for a press that was
    held (one answered at once said so in its own answer)."""
    told = {}
    for one in request.store.all_presses():
        kind = presses_rules.KINDS.get(one.kind)
        if (kind is not None and one.state == "done" and one.gave_up_at is not None and one.username == request.user and not one.told
                and request.store.tell_once(one.id)):
            told[view.key_of(one.identifier)] = press_handlers.result(one, kind, one.comment_seen_at is not None and one.rest_at is None)
    return told


def one_section(request: Request) -> Response:
    """One section's HTML, from what is kept: what `view.js` asks for to show where a pressed ticket is, so no full page
    is drawn and no board refresh is started. The board's runs are queued behind it, the one step it needs. A section that
    holds a press the board did not answer is settled here first, by reading that one ticket (never by sending the update
    again); the script says it was showing the hold (`held=1`), so the sentence of how it ended is said once, to that page."""
    if not request.user:
        return Response.redirect("/signin" + request.frame_suffix)
    project = request.project
    kept = project.store.load_list()
    key = request.query.get("key", "")
    sections = view.all_acts(section.snapshot(request), section.viewer_for(request), project.registration)
    if key in (view.TOP_KEY, "") or key not in sections:
        return Response.html(pages.render_for(request, "error.html", project="QA", heading="Not Found", detail="There is no such section."), 404)
    held = _settle_held(request, sections[key]) if kept is not None else None
    if held is not None:
        was = sections[key]
        sections = view.all_acts(section.snapshot(request), section.viewer_for(request, {key: held}), project.registration)
        if key not in sections:
            # The settle, or a read of the board made meanwhile, left the ticket no section: what it came to is still said, in its place.
            if not held:
                return Response.html(pages.render_for(request, "error.html", project="QA", heading="Not Found", detail="There is no such section."), 404)
            sections = {key: {"key": was["key"], "kind": view.TOP_KEY, "tab": was.get("tab", ""), "said": held, "place": None}}
    shown = sections[key]
    if kept is not None and not (shown.get("press") or {}).get("unconfirmed"):
        request.app.refresher.read_asked(project, ("runs",))         # a held section has no place to look for: nothing is queued for it
    return Response.html(pages.render_for(request, "_acts.html", acts=shown, csrf=request.session.csrf,
                                          phase=section.phase_of(request, request.query.get("phase", ""))))


# All the reads a page open makes for held presses share this many seconds. What does not fit is left to the poll or the next open.
OPEN_SETTLE_BUDGET_S = 2


def _settle_on_open(request: Request) -> None:
    """A held press is settled before the page is drawn, so one reload tells the truth: its ticket is read inside the request,
    every such read sharing ONE short budget (OPEN_SETTLE_BUDGET_S), so a dead board costs an open no more than that."""
    services = request.app.services
    deadline = Deadline(OPEN_SETTLE_BUDGET_S, services.monotonic)
    board = None
    for held in request.project.store.all_presses():
        if not settle.held_by(held, request.now):
            continue
        if deadline.remaining() <= 0:
            break
        board = board or services.board_for(request.project, deadline)
        settle_press(request, held, board)


def settle_press(request: Request, press, board=None) -> bool:
    """Reads the press's ticket (alone) and acts on the record, when no read for it was begun within one ticket's floor and
    none ended in them, whoever asked; otherwise the kept state stands. A read that failed counts as the attempt: it is noted when
    it ended, so a board that does not answer is asked no more often. True when the read found the comment with the label still on."""
    store = request.store
    if not store.touch_read(press.id, request.now, section.ticket_floor_s(request)):
        return False
    signs, _ = settle.read(board or section.board_for_press(request), press, agents=getattr(section.snapshot(request), "agents", None))
    if signs is None:
        store.note_read(press.id, request.app.clock())
        return False
    if settle.apply(request.store, press, signs, request.now, request.app.clock()) != presses_rules.WAIT:
        request.app.refresher.changed(request.project)          # W-J8: a settle is waited on: the next read of the lists is not floored
    return signs.carries and signs.commented


def _settle_held(request: Request, acts) -> Optional[str]:
    """Settles the section's press when it is held, by reading its ticket alone. None when nothing of the kind was held here;
    otherwise the sentence to show: empty unless the page said it was showing the hold (`held=1`), it is the presser who asks, and
    the sentence has not been given to a page before."""
    ticket_id, round_ = acts.get("ticket_id"), acts.get("round")
    store = request.store
    if not ticket_id or not round_:
        return None
    press = store.live_press(ticket_id, round_)
    applying = False
    if press is not None and settle.held_by(press, request.now):
        applying = settle_press(request, press)
    elif press is None or presses_rules.landed_unsent(press):          # W-H16: one landed without its comment is watched for it too
        back = settle.given_back_press(store, ticket_id, round_, request.now)
        if back is not None and store.touch_read(back.id, request.now, section.ticket_floor_s(request)):
            late = settle.settle_late(store, section.board_for_press(request), ticket_id, round_, request.now)
            if late in (settle.LATE_WORDS, settle.LATE_KEPT):
                request.app.refresher.changed(request.project)      # W-J8: it stands again as done
            if late in (settle.LATE_WORDS, settle.LATE_KEPT) and request.query.get("held") == "1" and back.username == request.user:
                return late
        elif back is None and request.query.get("held") != "1":
            return None
    elif request.query.get("held") != "1":
        return None
    if request.query.get("held") != "1":
        return ""
    latest = store.latest_press(ticket_id, round_)
    kind = presses_rules.KINDS.get(latest.kind) if latest else None
    if latest is None or kind is None or latest.username != request.user:
        return ""
    if latest.state == "done" and store.tell_once(latest.id):
        return press_handlers.result(latest, kind, applying)
    if latest.state == "superseded" and latest.unsent_at is not None and store.tell_once(latest.id):
        return view.unsent_words(latest, bool(latest.draft_ids))
    if latest.state == "superseded" and latest.given_back_at is not None and store.tell_once(latest.id):
        return press_handlers.given_back_words(kind.first_line)
    return ""
