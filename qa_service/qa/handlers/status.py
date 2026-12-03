"""The status page: what is on dev and what is live, per app. Drawn from what is kept; the reads happen behind it."""
from .. import pages, statuspage
from . import harness as harness_runs
from ..web import Request, Response


def get(request: Request) -> Response:
    if not request.user:
        return Response.redirect("/signin" + request.frame_suffix)
    if request.host != request.project.registration.qa_host:
        return Response.html(pages.render_for(request, "error.html", project="QA", heading="Not Found",
                                              detail="There is nothing at this address."), 404)
    app, project = request.app, request.project
    app.refresher.on_open(project, with_git=True)
    page = statuspage.build(project.registration, project.store.load_list(), project.store.load_accepted(),
                            project.store.load_statuses(),
                            project.store.load_aheads(), request.now,
                            harness=harness_runs.status_lines(request, project.store.load_statuses()))
    return Response.html(pages.render_for(request, "status.html", nav=True, project=project.registration.project, user=request.user,
                                      host=request.host, csrf=request.session.csrf, page=page))
