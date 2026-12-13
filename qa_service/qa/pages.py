"""The one Jinja2 environment. Autoescape is on for every template: the pages show text
that agents and people wrote."""
import os

from jinja2 import Environment, FileSystemLoader, StrictUndefined, pass_context

from . import archive, comments, fresh, lanes_page, markdown, tabs, team, text, ticket_links
from .board import api_base, issue_url

TEMPLATES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")

ENVIRONMENT = Environment(
    loader=FileSystemLoader(TEMPLATES),
    autoescape=True,
    undefined=StrictUndefined,   # a name a page uses but is not given is an error, not an empty string
)
ENVIRONMENT.filters["addresses"] = text.addresses


@pass_context
def _markdown(context, value, *args, **options):
    """Text from the board drawn as Markdown (markdown.render), with what the kept lists say of each ticket identifier in it (W-J7): the
    page's own index (`qa.ticket_links`, made by render_for), so every place that draws such text links an identifier by one rule."""
    shell = context.get("qa")
    if "ticket_links" not in options and isinstance(shell, dict):
        options["ticket_links"] = shell.get("ticket_links")
    return markdown.render(value, *args, **options)


ENVIRONMENT.filters["markdown"] = _markdown
ENVIRONMENT.globals["max_note"] = comments.MAX_NOTE
# The prints of the parts of the view the page re-draws by itself (W-H7).
ENVIRONMENT.filters["head_print"] = fresh.head_print
ENVIRONMENT.filters["acts_print"] = fresh.acts_print
# W-J5: a tab's board of six lanes, its print, the address of an open card, and the width the lanes are drawn from.
ENVIRONMENT.filters["board_print"] = fresh.board_print
# W-J6: `phase` is the render's own (a kept goal's id, or nothing): an address carries the board's filter only when it is one.
ENVIRONMENT.globals["card_href"] = lambda tab, identifier, framed, phase="": tabs.address(tab, framed, extra=(("card", identifier),),
                                                                                         phase=phase if isinstance(phase, str) else "")
ENVIRONMENT.globals["lanes_wide"] = lanes_page.WIDE_QUERY
ENVIRONMENT.globals["ticket_on_board"] = issue_url          # a card with no section leads to its ticket on the registered board
ENVIRONMENT.globals["lanes_under"] = lanes_page.UNDER
ENVIRONMENT.globals["lane_policy"] = lanes_page.POLICY        # W-J24: each lane's tooltip (the spec's table), by lane
ENVIRONMENT.globals["done_lane"] = lanes_page.DONE
ENVIRONMENT.globals["policy_words"] = {"tags": lanes_page.POLICY_TAGS, "who": lanes_page.POLICY_WHO}
ENVIRONMENT.globals["starts_words"] = lanes_page.starts_words
ENVIRONMENT.globals["not_counted"] = lanes_page.NOT_COUNTED
ENVIRONMENT.globals["team_line"] = team.LINE                  # W-J12: an Open to answer section's one line in the stacked list
ENVIRONMENT.globals["team_round"] = team.ROUND
ENVIRONMENT.globals["team_not_here"] = team.NOT_SENT_HERE
# The Archive's fixed sentences (W-H11), from the one place they are written.
ENVIRONMENT.globals["archive_words"] = {"being_read": archive.BEING_READ, "rundown_being_read": archive.RUNDOWN_BEING_READ,
                                        "reload": archive.RUNDOWN_RELOAD, "no_rundown": archive.NO_RUNDOWN, "page": archive.PAGE}


def render(name: str, **values) -> str:
    with markdown.page_budget():      # one page's Markdown work is bounded as a whole
        return ENVIRONMENT.get_template(name).render(**values)


def render_for(request, name: str, nav: bool = False, **values) -> str:
    """A page of the window: it knows if it is framed, which origins may frame it and, when `nav`
    is set (a signed-in page), the service's entries and the project's links."""
    # Asked only for a signed-in page: an error page drawn after a failed read of the users must not read them again.
    presser = bool(nav and request.user in request.registry.by_host(request.host).registration.pressers)
    shell = {"suffix": request.frame_suffix, "framed": bool(request.frame_suffix), "nav": nav, "presser": presser,
             "origins": " ".join(request.project.registration.dev_origins),
             "links": request.project.registration.links,
             # what a note is drawn with, as a comment is: the board's address, for a board link, and the ticket prefix, for an identifier
             "board_base": api_base(request.project.registration.board.base_url), "ticket_prefix": request.project.registration.board.ticket_prefix,
             # a try run's section watches (services.PagePeriods, set only by the try harness); "" draws nothing
             "watch": request.app.services.page_periods.watch() if request.app.services.page_periods is not None else ""}
    if nav or request.user:
        # W-J7: where an identifier in the board's text leads, from the kept lists, read only when a text holds one
        shell["ticket_links"] = ticket_links.Lazy(lambda: _index(request, values.get("phase"), values.get("page")))
    return render(name, qa=shell, **values)


def _index(request, phase, page=None) -> "ticket_links.Index":
    from . import lanes, view               # the kept lists and the sections, as the page's own parts read them
    from .handlers import section
    held = request.project.store.load_archive()
    found = section.snapshot(request)
    # The sections the page draws: the built page's own (view.build) when this is one, else by the same rule from what is kept.
    sections = page["sections"] if isinstance(page, dict) and "sections" in page else view.link_sections(found, section.viewer_for(request))
    return ticket_links.index_of(lanes.kept_of(request.project), archive.Kept.from_json(held.body if held else None), sections,
                                 found.projects if found is not None else None, found.planning_project_id if found is not None else "",
                                 framed=bool(request.frame_suffix), phase=phase if isinstance(phase, str) else "")
