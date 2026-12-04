"""The signed-in page: the kept list at once, the board and the apps read again behind it."""
from .. import chat, chat_flow, pages, pulls, view
from . import harness as harness_runs, section
from ..web import Request, Response


def get(request: Request) -> Response:
    if not request.user:
        return Response.redirect("/signin" + request.frame_suffix)
    app, project = request.app, request.project
    app.refresher.on_open(project, with_git=False, with_pulls=True)       # the git host is read behind this page, never in its request
    kept = project.store.load_list()
    said = project.store.take_results(request.session_token, request.now)       # what a press without script came back with
    page = view.build(project.registration, kept, project.store.load_statuses(), request.now, app.framework_commit,
                      section.viewer_for(request, said), held=_held(project),
                      tab=request.query.get("tab", ""), framed=bool(request.frame_suffix), **harness_runs.parts_for_view(request, said))
    return Response.html(pages.render_for(request, "view.html", nav=True, project=project.registration.project, user=request.user,
                                      host=request.host, csrf=request.session.csrf, page=page, chat=_chat(project)))


def _chat(project):
    """The board chat's part of the page (W-H5): None, and nothing drawn, unless its switch is on and the project has a chat key."""
    if not chat_flow.drawn(project):
        return None
    return {"max_message": chat.MAX_MESSAGE_CHARS, "max_turns": chat.MAX_TURNS}


def _held(project) -> pulls.Held:
    """The pull requests and branches the store keeps, as the pure rules read them."""
    lists = {repo: (found, row.read_at) for repo, row in project.store.load_pulls().items()
             if row.read_at is not None and (found := pulls.from_json(row.body)) is not None}
    # A board branch that redaction or the cut changed is left out: it is never compared for equality.
    return pulls.Held(lists, {ticket: row.branch for ticket, row in project.store.load_branches().items() if row.branch and not row.branch_cut})


def one_section(request: Request) -> Response:
    """One section's HTML, from what is kept: what `view.js` asks for to show where a pressed ticket is, so no full page
    is drawn and no board refresh is started. The board's runs are queued behind it, the one step it needs."""
    if not request.user:
        return Response.redirect("/signin" + request.frame_suffix)
    project = request.project
    kept = project.store.load_list()
    sections = view.all_acts(section.snapshot(request), section.viewer_for(request), project.registration)
    key = request.query.get("key", "")
    if key in (view.TOP_KEY, "") or key not in sections:
        return Response.html(pages.render_for(request, "error.html", project="QA", heading="Not Found", detail="There is no such section."), 404)
    if kept is not None:
        request.app.refresher.read_behind(project, ("runs",))
    return Response.html(pages.render_for(request, "_acts.html", acts=sections[key], csrf=request.session.csrf))
