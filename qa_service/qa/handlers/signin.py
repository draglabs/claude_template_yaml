"""Sign-in and sign-out. Nothing is stored for a form that has not been signed in from: its
token is a MAC of a cookie (see signin.issue_form_token), so a visit writes no row."""
from typing import Optional

from .. import pages, signin
from ..web import SIGNIN_FORM_COOKIE, Request, Response

BAD_LOGIN = "That username and password do not match."


def _form(request: Request, message: Optional[str], status: int = 200) -> Response:
    token = signin.form_token_for(request.signing_key, request.host, request.cookies.get(SIGNIN_FORM_COOKIE), request.now)
    cookie = None
    if token is None:
        cookie, token = signin.issue_form_token(request.signing_key, request.host, request.now, signin.new_token())
    response = Response.html(pages.render_for(request, "signin.html", project=request.project.registration.project,
                                          host=request.host, csrf=token, message=message), status)
    if cookie:
        response.set_cookie(SIGNIN_FORM_COOKIE, cookie, signin.SIGNIN_FORM_SECONDS)
    return response


def get(request: Request) -> Response:
    if request.user:
        return Response.redirect("/" + request.frame_suffix)
    return _form(request, None)


BUSY = "Sign-in is busy just now. Wait a moment and try again. This was not counted as a wrong try."


def post(request: Request) -> Response:
    """Every sign-in takes a hashing slot first, so a busy answer is the same whoever it names and counts for nothing."""
    try:
        with signin.hash_slot():
            return _post(request)
    except signin.HashBusy:
        return _form(request, BUSY, 503)


def _post(request: Request) -> Response:
    username = signin.normalise_username(request.form.get("username", ""))
    password = request.form.get("password", "")
    users = request.registry.users(request.project.registration.project)
    like = signin.costliest(users.values())     # so a made-up name costs what the dearest real one does
    if username is None:
        signin.verify_nothing(password, like)
        return _form(request, BAD_LOGIN, 401)
    # One transaction: the lock check and the charge for this try. A right password clears it below.
    _, allowed = request.store.charge_attempt(username, request.now, signin.after_failure)
    if not allowed:
        return _form(request, "Too many wrong tries. This username is locked for %d minutes."
                     % (signin.LOCK_SECONDS // 60), 429)
    stored = users.get(username)
    if stored is None:
        signin.verify_nothing(password, like)
        return _form(request, BAD_LOGIN, 401)
    if not signin.verify_password(stored, password):
        return _form(request, BAD_LOGIN, 401)
    request.store.clear_failures(username)
    if request.session_token:
        request.store.delete_session(request.session_token)     # signing in again does not leave the old row
    token, _ = request.store.create_session(request.host, username, request.now, signin.SESSION_SECONDS,
                                            signin.fingerprint(stored))
    response = Response.redirect("/" + request.frame_suffix)
    response.set_session_cookie(token, signin.SESSION_SECONDS)
    response.clear_cookie(SIGNIN_FORM_COOKIE)
    return response


def signout(request: Request) -> Response:
    if request.session_token:
        request.store.delete_session(request.session_token)
    response = Response.redirect("/signin" + request.frame_suffix)
    response.clear_session_cookie()
    return response
