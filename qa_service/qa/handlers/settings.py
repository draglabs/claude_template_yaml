"""The settings page: a project's secrets, facts and users, changed by its pressers with no file edit or restart.

A change is decided by settings_rules (from the files as they are), tried where it needs it (settings_try),
then made under the project's one lock from the files as they are THEN, so two changes at once lose neither.
A refusal is a 400 with one sentence and changes nothing. The page never renders a stored secret.
"""
import logging
import sqlite3

from .. import chat, chat_flow, fresh, pages, settings_page, settings_rules as rules, settings_try, signin, switches
from ..registry import PartialWrite
from ..web import Request, Response

ACTIONS = {
    "/settings/secret": rules.set_secret,
    "/settings/token": rules.make_project_token,
    "/settings/webhook-secret/remove": rules.remove_webhook_secret,
    "/settings/release-token/remove": rules.remove_release_token,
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


SECRET_FIELDS = ("value", "password", "confirm", "git_token", "app_token", "board_key", "webhook_secret", "csrf_token")
SOMETHING_ELSE = "Something else changed this project while this was being saved. Send it again. Nothing was changed."
log = logging.getLogger("qa")


def _typed(request: Request) -> dict:
    """What was typed into a form that was refused, to draw it again: never a secret or a password field."""
    form = request.form
    kept = {key: value for key, value in form.items() if key not in SECRET_FIELDS and not key.startswith(("token_", "release_token_"))}
    return {"action": request.path, "name": form.get("name", ""), "fields": kept}


NOTHING_TYPED = {"action": "", "name": "", "fields": {}}


def _page(request: Request, message: str = "", ok: bool = True, status: int = 200, new_token: str = "",
          typed: dict = NOTHING_TYPED) -> Response:
    project = request.registry.by_host(request.host)          # what is kept now, not what this request began with
    registration = project.registration
    users = list(request.registry.users(registration.project))
    page = settings_page.build(registration, project.secrets, users, project.store.last_secret_changes(),
                               project.store.load_changes(settings_page.RECORD_ROWS))
    return Response.html(pages.render_for(request, "settings.html", nav=True, project=registration.project, user=request.user,
                                          host=request.host, csrf=request.session.csrf, page=page, message=message, ok=ok,
                                          new_token=new_token, typed=typed, switches=switches.listing(project),
                                          follows=settings_page.follows_words(fresh.lists_floor_s(request.app.services.page_periods)),
                                          chat=_chat_part(request, project)), status)


CHAT_ROWS = 20


def _chat_part(request: Request, project):
    """The board chat's part of the page (W-H5): its key, its daily ceiling, what was used today and the last messages' counts."""
    store = project.store
    return settings_page.chat_part(project.secrets, store.last_secret_changes(), store.chat_ceiling() or chat.DAILY_CEILING_DEFAULT,
                                   store.chat_used(chat_flow.day_of(request.now)), store.chat_rows(CHAT_ROWS))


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
    flying = {row.tab: row.state for row in request.store.releases_in_flight()}
    return rules.Base(registration, secrets, request.user, registry.min_n, registry.hash_n, signin.new_salt(), signin.new_token(), flying)


def _finish_up(request: Request, store, change: rules.Change) -> list:
    """What follows a replaced file. Each step is tried on its own; the ones that did not finish are named."""
    unfinished = []
    try:
        for what, secret in change.records:
            store.record_change(request.now, request.user, what, secret)
    except (sqlite3.Error, OSError) as error:
        log.error("settings: the record was not written: %s", type(error).__name__)
        unfinished.append("writing the record of this change")
    for username in change.ends_sessions_of:
        try:
            store.delete_sessions_for(username)
        except (sqlite3.Error, OSError) as error:
            log.error("settings: sessions were not ended: %s", type(error).__name__)
            unfinished.append("ending the sessions of %s (they end at their next request anyway)" % username)
    for username in change.drops_drafts_of:
        try:
            store.delete_all_drafts_of(username)
        except (sqlite3.Error, OSError) as error:
            log.error("settings: drafts were not dropped: %s", type(error).__name__)
            unfinished.append("dropping the drafts of %s" % username)
    for app in change.forgets:
        try:
            store.forget_app(app)
        except (sqlite3.Error, OSError) as error:
            log.error("settings: kept state was not dropped: %s", type(error).__name__)
            unfinished.append("dropping what was kept for the app %s" % app)
    try:
        store.forget_pulls(change.forgets_pulls)
    except (sqlite3.Error, OSError) as error:
        log.error("settings: kept pull requests were not dropped: %s", type(error).__name__)
        unfinished.append("dropping the pull requests kept for a changed git project")
    return unfinished


def post(request: Request) -> Response:
    denied = _gate(request)
    if denied:
        return denied
    action, form = ACTIONS[request.path], request.form
    registry, name = request.registry, request.project.registration.project
    try:
        for _ in range(2):
            # Decide and try from the files as they are, with no lock held while the board or a host is asked.
            base = _base(request)
            first = action(base, form)
            if first.tries:
                tried = settings_try.candidate(registry.by_host(request.host), base, first, registry.min_n)
                problem = settings_try.run(first.tries, tried, request.app.services)
                if problem:
                    raise rules.Refused(problem)
            # Then decide again from the files as they are now. If that needs other tries than were made, the
            # lock is let go and the whole change starts again; otherwise it is made in this one hold of the lock.
            with registry.lock(name):
                change = action(_base(request), form)
                if change.tries != first.tries:
                    continue
                store = registry.by_host(request.host).store
                try:
                    store.check_writable()           # the step most likely to fail goes before any file is replaced
                except sqlite3.Error as error:
                    log.error("settings: the record cannot be written: %s", type(error).__name__)
                    return _page(request, "The project's record cannot be written, so the change was not made. "
                                 "Nothing was changed.", ok=False, status=500, typed=_typed(request))
                registry.commit(name, change.registration, change.secrets)
                unfinished = _finish_up(request, store, change)
                # W-J8: what is read may change with it (the board's key, its prefix), as with a switch: the floor lifts, once a floor.
                request.app.refresher.changed(registry.by_host(request.host), free=True)
            break
        else:
            raise rules.Refused(SOMETHING_ELSE)
    except rules.Refused as refused:
        return _page(request, str(refused), ok=False, status=400, typed=_typed(request))
    except PartialWrite as partial:
        return _page(request, str(partial), ok=False, status=500)
    if request.user in change.ends_sessions_of:
        response = Response.redirect("/signin" + request.frame_suffix)
        response.clear_session_cookie()
        return response
    if unfinished:
        return _page(request, "The change was made, but this did not finish: %s." % "; ".join(unfinished), ok=False,
                     new_token=change.shown_once or "")
    return _page(request, change.done, new_token=change.shown_once or "")
