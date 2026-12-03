"""The settings page: a project's secrets, facts and users, changed by its pressers with no file edit or restart.

A change is decided by settings_rules (from the files as they are), tried where it needs it (settings_try),
then made under the project's one lock from the files as they are THEN, so two changes at once lose neither.
A refusal is a 400 with one sentence and changes nothing. The page never renders a stored secret.
"""
from .. import pages, settings_page, settings_rules as rules, settings_try, signin
from ..web import Request, Response

ACTIONS = {
    "/settings/secret": rules.set_secret,
    "/settings/token": rules.make_project_token,
    "/settings/webhook-secret/remove": rules.remove_webhook_secret,
    "/settings/app": rules.add_app,
    "/settings/app/edit": rules.edit_app,
    "/settings/app/remove": rules.remove_app,
    "/settings/board": rules.set_board,
    "/settings/git-api": rules.set_git_api_url,
    "/settings/harness-webhook": rules.set_harness_webhook,
    "/settings/links": rules.set_links,
    "/settings/releases": rules.set_releases,
    "/settings/look": rules.set_look,
    "/settings/user": rules.add_user,
    "/settings/user/remove": rules.remove_user,
    "/settings/password": rules.set_password,
    "/settings/presser": rules.add_presser,
    "/settings/presser/remove": rules.remove_presser,
}


def _gate(request: Request):
    """None for a signed-in presser on the QA host; else the answer to give."""
    if request.host != request.project.registration.qa_host:
        return Response.html(pages.render_for(request, "error.html", project="QA", heading="Not Found",
                                              detail="There is nothing at this address."), 404)
    if not request.user:
        return Response.redirect("/signin" + request.frame_suffix)
    if request.user not in request.registry.by_host(request.host).registration.pressers:
        return Response.html(pages.render_for(request, "error.html", nav=True, project="QA", heading="Forbidden",
                                              detail="You may not use this page."), 403)
    return None


def _page(request: Request, message: str = "", ok: bool = True, status: int = 200, new_token: str = "") -> Response:
    project = request.registry.by_host(request.host)          # what is kept now, not what this request began with
    registration = project.registration
    users = list(request.registry.users(registration.project))
    page = settings_page.build(registration, project.secrets, users, project.store.last_secret_changes(),
                               project.store.load_changes(settings_page.RECORD_ROWS))
    return Response.html(pages.render_for(request, "settings.html", nav=True, project=registration.project, user=request.user,
                                          host=request.host, csrf=request.session.csrf, page=page, message=message, ok=ok,
                                          new_token=new_token), status)


def get(request: Request) -> Response:
    denied = _gate(request)
    if denied:
        return denied
    if request.frame_suffix:
        # The page is never framed: the window only links to it, in the whole tab.
        return Response.html(pages.render_for(request, "settings_link.html", project=request.project.registration.project,
                                              host=request.host))
    return _page(request)


def _base(request: Request) -> rules.Base:
    registry = request.registry
    registration, secrets = registry.read_files(request.project.registration.project)
    return rules.Base(registration, secrets, request.user, registry.min_n, registry.hash_n, signin.new_salt(), signin.new_token())


def post(request: Request) -> Response:
    denied = _gate(request)
    if denied:
        return denied
    action, form = ACTIONS[request.path], request.form
    registry, name = request.registry, request.project.registration.project
    try:
        # Decide and try from the files as they are, with no lock held while the board or a host is asked.
        base = _base(request)
        first = action(base, form)
        if first.tries:
            tried = settings_try.candidate(registry.by_host(request.host), base, first, registry.min_n)
            problem = settings_try.run(first.tries, tried, request.app.services)
            if problem:
                raise rules.Refused(problem)
        # Then decide again from the files as they are now and make the change, in one hold of the lock.
        with registry.lock(name):
            change = action(_base(request), form)
            registry.commit(name, change.registration, change.secrets)
            store = registry.by_host(request.host).store
            for what, secret in change.records:
                store.record_change(request.now, request.user, what, secret)
            for username in change.ends_sessions_of:
                store.delete_sessions_for(username)
    except rules.Refused as refused:
        return _page(request, str(refused), ok=False, status=400)
    if request.user in change.ends_sessions_of:
        response = Response.redirect("/signin" + request.frame_suffix)
        response.clear_session_cookie()
        return response
    return _page(request, change.done, new_token=change.shown_once or "")
