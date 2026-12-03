"""The signed-in page: the kept list at once, the board read again behind it."""
from .. import pages, view
from ..answer import Deadline
from ..web import Request, Response

# What opening the page may spend on the apps' dev sites, all of them together.
APP_BUDGET_S = 8


def get(request: Request) -> Response:
    if not request.user:
        return Response.redirect("/signin" + request.frame_suffix)
    app, project = request.app, request.project
    kept = project.store.load_list()
    if kept is None or kept.body is None:
        app.refresher.read_first(project)
        kept = project.store.load_list()
    else:
        app.refresher.read_behind(project)
    sites = app.services.appsite_for(project, Deadline(APP_BUDGET_S, app.services.monotonic))
    statuses = [(repo.name, sites.status(repo.name, "dev")) for repo in project.registration.repos]
    page = view.build(project.registration, kept, statuses, request.now, app.framework_commit)
    return Response.html(pages.render_for(request, "view.html", nav=True, project=project.registration.project, user=request.user,
                                      host=request.host, csrf=request.session.csrf, page=page))
