"""The calls a project's own build or job makes, with the project's token and not a browser's session.

Each handler here is reached only after wsgi.py has checked the bearer token (see API_ROUTES there), so it
may assume the caller is the project's own job. Every answer is JSON and none carries the token.
"""
from .. import appsite, harness, view
from ..web import Request, Response
from ..wellformed import undecodable_at


def _refused(status: int, detail: str) -> Response:
    return Response.json({"error": detail}, status)


def post_status(request: Request) -> Response:
    """What an app's build says is running, for an app that cannot be asked. The latest per app and environment is kept."""
    raw = request.body_bytes()
    where = undecodable_at(raw)
    if where:                   # kept only as it was sent: never decoded with a replacement character
        return _refused(400, "The status was refused: %s is not UTF-8." % where)
    parsed = appsite.parse_status(raw.decode("utf-8"), None, None, subject="the posted status", secrets=request.project.secrets.all_values())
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


def post_harness(request: Request) -> Response:
    """A harness run, kept whole. Every post is a run of its own: none replaces another. The newest runs of an app
    are kept, up to the store's bound."""
    names = [repo.name for repo in request.project.registration.repos]
    raw = request.body_bytes(harness.BODY_MAX_BYTES)
    where = undecodable_at(raw)
    if where:                   # kept only as it was sent: never decoded with a replacement character
        return _refused(400, "The run was refused: %s is not UTF-8." % where)
    parsed = harness.parse_run(raw.decode("utf-8"), names, request.now)
    if not parsed.ok:
        return _refused(parsed.status or 400, "The run was refused: %s." % parsed.problem)
    run = parsed.value
    deployed = dict(view.commits_of(request.project.registration, request.store.load_statuses()))
    run_id = request.store.keep_run(run, request.now, deployed.get(run.app))
    return Response.json({"ok": True, "run": run_id, "app": run.app, "commit": run.commit,
                          "passed": run.count("passed"), "failed": run.count("failed"), "skipped": run.count("skipped")})
