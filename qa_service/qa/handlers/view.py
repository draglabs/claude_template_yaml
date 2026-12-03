"""The signed-in page: the kept list at once, the board and the apps read again behind it."""
from .. import pages, view
from . import harness as harness_runs, section
from ..web import Request, Response


def get(request: Request) -> Response:
    if not request.user:
        return Response.redirect("/signin" + request.frame_suffix)
    app, project = request.app, request.project
    app.refresher.on_open(project, with_git=False)       # this page never reaches the git host
    kept = project.store.load_list()
    said = project.store.take_results(request.session_token, request.now)       # what a press without script came back with
    page = view.build(project.registration, kept, project.store.load_statuses(), request.now, app.framework_commit,
                      section.viewer_for(request, said), **harness_runs.parts_for_view(request, said))
    return Response.html(pages.render_for(request, "view.html", nav=True, project=project.registration.project, user=request.user,
                                      host=request.host, csrf=request.session.csrf, page=page))
