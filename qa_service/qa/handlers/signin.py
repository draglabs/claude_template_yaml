"""Sign-in and sign-out. The form is kept on an anonymous session so that its post carries a
token like every other post; signing in replaces that session with a new one."""
from typing import Optional

from .. import pages, signin
from ..web import Request, Response


def _form(request: Request, message: Optional[str], status: int = 200) -> Response:
    session = request.session
    token = None
    if session is None:
        token, csrf = request.store.create_session(request.host, None, request.now, signin.ANONYMOUS_SESSION_SECONDS)
    else:
        csrf = session.csrf
    response = Response.html(pages.render("signin.html", project=request.project.registration.project,
                                          host=request.host, csrf=csrf, message=message), status)
    if token:
        response.set_session_cookie(token, signin.ANONYMOUS_SESSION_SECONDS)
    return response


def get(request: Request) -> Response:
    if request.user:
        return Response.redirect("/")
    return _form(request, None)


def post(request: Request) -> Response:
    username = signin.normalise_username(request.form.get("username", ""))
    password = request.form.get("password", "")
    project = request.project.registration.project
    store = request.store
    if username is None:
        signin.verify_nothing(password)
        return _form(request, "That username and password do not match.", 401)
    if signin.is_locked(store.lock_state(username), request.now):
        return _form(request, "Too many wrong tries. This username is locked for %d minutes."
                     % (signin.LOCK_SECONDS // 60), 429)
    stored = request.registry.users(project).get(username)
    if stored is None:
        signin.verify_nothing(password)
        ok = False
    else:
        ok = signin.verify_password(stored, password)
    if not ok:
        store.record_failure(username, request.now, signin.after_failure)
        return _form(request, "That username and password do not match.", 401)
    store.clear_failures(username)
    store.delete_session(request.session_token)
    token, _ = store.create_session(request.host, username, request.now, signin.SESSION_SECONDS)
    response = Response.redirect("/")
    response.set_session_cookie(token, signin.SESSION_SECONDS)
    return response


def signout(request: Request) -> Response:
    request.store.delete_session(request.session_token)
    response = Response.redirect("/signin")
    response.clear_session_cookie()
    return response
