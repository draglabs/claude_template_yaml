"""The calls a project's own build or job makes, with the project's token and not a browser's session.

Each handler here is reached only after wsgi.py has checked the bearer token (see API_ROUTES there), so it
may assume the caller is the project's own job. Every answer is JSON and none carries the token.
"""
from .. import appsite
from ..web import Request, Response


def _refused(status: int, detail: str) -> Response:
    return Response.json({"error": detail}, status)


def post_status(request: Request) -> Response:
    """What an app's build says is running, for an app that cannot be asked. The latest per app and environment is kept."""
    parsed = appsite.parse_status(request.body_text(), None, None, subject="the posted status")
    if not parsed.ok:
        return _refused(400, "The status was refused: %s." % parsed.problem)
    status = parsed.value
    repo = next((repo for repo in request.project.registration.repos if repo.name == status.app), None)
    if repo is None:
        return _refused(404, "This project has no app registered as that name.")
    request.store.keep_posted(status.app, status.environment, request.now, status.to_json())
    answer = {"ok": True, "app": status.app, "environment": status.environment}
    address = repo.dev_status_url if status.environment == appsite.DEV else repo.prod_status_url
    if address:
        answer["note"] = "This app is asked at its status address, so what it answers wins over this post."
    return Response.json(answer)
