"""The one Jinja2 environment. Autoescape is on for every template: the pages show text
that agents and people wrote."""
import os

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from . import comments, markdown, text

TEMPLATES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")

ENVIRONMENT = Environment(
    loader=FileSystemLoader(TEMPLATES),
    autoescape=True,
    undefined=StrictUndefined,   # a name a page uses but is not given is an error, not an empty string
)
ENVIRONMENT.filters["addresses"] = text.addresses
ENVIRONMENT.filters["markdown"] = markdown.render
ENVIRONMENT.globals["max_note"] = comments.MAX_NOTE
ENVIRONMENT.globals["FOLD_CHARS"] = markdown.FOLD_CHARS


def render(name: str, **values) -> str:
    return ENVIRONMENT.get_template(name).render(**values)


def render_for(request, name: str, nav: bool = False, **values) -> str:
    """A page of the window: it knows if it is framed, which origins may frame it and, when `nav`
    is set (a signed-in page), the service's entries and the project's links."""
    # Asked only for a signed-in page: an error page drawn after a failed read of the users must not read them again.
    presser = bool(nav and request.user in request.registry.by_host(request.host).registration.pressers)
    shell = {"suffix": request.frame_suffix, "framed": bool(request.frame_suffix), "nav": nav, "presser": presser,
             "origins": " ".join(request.project.registration.dev_origins),
             "links": request.project.registration.links}
    return render(name, qa=shell, **values)
