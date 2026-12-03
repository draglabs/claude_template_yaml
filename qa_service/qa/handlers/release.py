"""The Release Manager: its page, and the press of a release button. Served at /release on the project's one host."""
from typing import Dict, Optional

from .. import pages, release_flow, release_page, releases
from ..appsite import DEV
from ..registry import releases_of
from ..web import Request, Response
from . import section

PAGE = "/release"


def _page(request: Request, said: Dict[str, str], confirm: Optional[dict] = None, status: int = 200) -> Response:
    may_press = request.user in request.project.registration.pressers
    project, store = request.project, request.store
    registration = project.registration
    rows = store.load_statuses()
    from .. import statuses
    runs = {}
    for release in releases_of(registration):
        repo = next(one for one in registration.repos if one.name == release.repo)
        seen = statuses.for_repo(repo, DEV, rows)
        found = store.latest_run(repo.name, seen.status.commit) if seen.current and seen.status else None
        runs[repo.name] = {"failed": found.row.failed, "skipped": found.row.skipped} if found else None
    approvals = {release.name: store.release_approvals(release.name, 50) for release in releases_of(registration)}
    page = release_page.build(registration, project.secrets.release_tokens, store.load_release_facts(), rows, store.load_list(),
                              store.load_accepted(), runs, approvals, said, request.now, may_press)
    if confirm:
        for tab in page["tabs"]:
            if tab["name"] == confirm["tab"]:
                tab["confirm"] = dict(confirm, comment=release_page.follow_version(confirm["comment"], tab["tag"], confirm["tag"]))
    return Response.html(pages.render_for(request, "release.html", project=registration.project, user=request.user, host=request.host,
                                          csrf=request.session.csrf, page=page, confirming=bool(confirm)), status)


def get(request: Request) -> Response:
    if not request.user:
        return Response.redirect("/signin")
    if request.user in request.project.registration.pressers:
        request.app.refresher.on_open_release(request.project)      # what a non-presser sees is what is kept, and their open reads nothing
    said = request.store.take_results(request.session_token, request.now)
    return _page(request, said)


def _answered(request: Request, tab: str, outcome) -> Response:
    """The sentence a post came back with, kept for the tab it names and drawn there. A tab that is not there has no place on the page,
    so its sentence goes to the top and nothing is kept under a key made of what was typed."""
    if releases.named(releases_of(request.project.registration), tab) is None:
        request.store.put_result(request.session_token, release_page.TOP_KEY, outcome.sentence, request.now)
        return Response.redirect(PAGE)
    key = release_page.key_of(tab)
    request.store.put_result(request.session_token, key, outcome.sentence, request.now)
    return Response.redirect(PAGE + "#" + key)


def press(request: Request) -> Response:
    refused = section.gate(request)         # only a signed-in presser
    if refused:
        return refused
    form = request.form
    tab = form.get("tab", "").strip()
    outcome = release_flow.press(request, tab, form)
    if outcome.state == "confirm":
        return _page(request, {}, {"tab": tab, "sentence": outcome.sentence, "version": form.get("version", "").strip(),
                                   "comment": form.get("comment", ""), "commit": form.get("commit", "").strip(),
                                   "tag": outcome.tag or form.get("version", "").strip(),
                                   "names": ",".join(name for name, _ in outcome.unsettled)})
    return _answered(request, tab, outcome)


def recheck(request: Request) -> Response:
    """Check a held release again, or give it up: one post, behind the same gate as a press."""
    refused = section.gate(request)
    if refused:
        return refused
    tab = request.form.get("tab", "").strip()
    outcome = release_flow.recheck(request, tab)
    return _answered(request, tab, outcome)
