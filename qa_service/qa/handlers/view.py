"""The signed-in page. For now it names the project; the view itself is a later item's."""
from .. import pages
from ..web import Request, Response


def get(request: Request) -> Response:
    if not request.user:
        return Response.redirect("/signin")
    return Response.html(pages.render("home.html", project=request.project.registration.project,
                                      user=request.user, host=request.host, csrf=request.session.csrf))
