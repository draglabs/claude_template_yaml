"""The harness page, "Run it again", and the harness words the view and the status page carry.

What is said about a run is decided in harness.py; this reads what is kept and hands it over. Run it again calls
the webhook once and answers in one sentence in the place of the button.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, Mapping, Optional
from urllib.parse import urlencode

from .. import archive, harness, pages, tabs, view
from . import archive as archive_handlers, section
from ..webhook import Ask
from ..web import Request, Response
from ..wellformed import MAX_ID, whole_number

# The most runs the page lists at once. When more match, it says so and asks for a narrower filter.
RUNS_SHOWN = 100
NOT_A_PRESSER = "Only a person this project names as a presser can ask for a run again. Nothing was sent."
FILTERS = ("commit", "suite", "case")
_HEX = re.compile(r"[0-9a-fA-F]{1,64}")
RESULT_KEY = "harness-"


def deployed_commits(request: Request) -> Dict[str, Optional[str]]:
    """Each app's deployed commit; None for an app whose dev status is not its present word."""
    return dict(view.commits_of(request.project.registration, request.store.load_statuses()))


def _tested(request: Request) -> Dict[str, Dict[str, Any]]:
    found = {}
    for name, commit in deployed_commits(request).items():
        run = request.store.latest_run(name, commit) if commit else None
        found[name] = harness.tested(commit, run, request.now)
    return found


def _rerun(request: Request) -> Dict[str, str]:
    return harness.rerun_state(request.project.registration, request.project.secrets,
                               request.user in request.project.registration.pressers)


def parts_for_view(request: Request, said: Mapping[str, str]) -> Dict[str, Any]:
    """What the view's section 4 is built from: each app's latest run for its deployed commit, whether Run it again
    is drawn, and the sentence a press of it came back with."""
    return {"tested": _tested(request), "rerun": _rerun(request),
            "harness_said": {key[len(RESULT_KEY):]: sentence for key, sentence in said.items() if key.startswith(RESULT_KEY)}}


def status_lines(request: Request) -> Dict[str, Dict[str, str]]:
    """app -> the status page's harness words and link, from the same `tested` the view uses."""
    return {name: harness.status_line(summary, request.frame_suffix) for name, summary in _tested(request).items()}


def _not_found(request: Request) -> Response:
    return Response.html(pages.render_for(request, "error.html", project="QA", heading="Not Found",
                                          detail="There is nothing at this address."), 404)


def _filters(request: Request) -> Dict[str, str]:
    from urllib.parse import parse_qs
    query = parse_qs(request.environ.get("QUERY_STRING", ""))
    return {name: (query.get(name) or [""])[0].strip()[:harness.MAX_TITLE] for name in FILTERS}


def get(request: Request) -> Response:
    if request.host != request.project.registration.qa_host:
        return _not_found(request)
    if not request.user:
        return Response.redirect("/signin" + request.frame_suffix)
    request.app.refresher.on_open(request.project, with_git=False)
    said = request.store.take_results(request.session_token, request.now)
    filters = _filters(request)
    commit = filters["commit"]
    if commit and not _HEX.fullmatch(commit):
        rows, total = [], 0           # a commit id is hex: anything else matches nothing, and nothing is asked of the file
    else:
        rows, total = request.store.load_runs(limit=RUNS_SHOWN, **filters)
    deployed = deployed_commits(request)
    latest = {}
    for name, sha in deployed.items():
        found = request.store.latest_run(name, sha) if sha else None
        latest[name] = found.row.id if found else None
    opened = None
    wanted = request.environ.get("QUERY_STRING", "")
    asked = _asked_run(wanted)
    if asked is not None:
        opened = request.store.load_run(asked[0]) if asked[0] is not None else None
    suffix = "&frame=1" if request.frame_suffix else ""
    shown = []
    for row in rows:
        keep = {name: value for name, value in filters.items() if value}
        shown.append({"row": row, "when": view.when_words(row.started), "label": harness.run_label(row, deployed.get(row.app), latest.get(row.app)),
                      "totals": harness.counts_words(row.passed, row.failed, row.skipped), "took": harness.duration_words(row.seconds),
                      "open": "/harness/?" + urlencode(dict({"run": row.id}, **keep)) + suffix,
                      "close": "/harness/?" + urlencode(keep) + suffix if keep or suffix else "/harness/",
                      "is_open": opened is not None and opened.row.id == row.id,
                      "detail": harness.tested(row.commit, opened, request.now) if opened is not None and opened.row.id == row.id else None})
    standalone = harness.tested(opened.row.commit, opened, request.now) if opened is not None and not any(item["is_open"] for item in shown) else None
    page = {"runs": shown, "standalone": standalone, "total": total, "filters": filters, "filtered": any(filters.values()),
            "cap": ("%d runs match; the newest %d are shown. Narrow the filter to see the others." % (total, RUNS_SHOWN)) if total > len(rows) else "",
            "missing_run": asked is not None and (asked[0] is None or opened is None) and not any(item["is_open"] for item in shown),
            "apps_many": len(request.project.registration.repos) > 1, "rerun": _rerun(request),
            "apps": [repo.name for repo in request.project.registration.repos],
            "said": {key[len(RESULT_KEY):]: sentence for key, sentence in said.items() if key.startswith(RESULT_KEY)}}
    return Response.html(pages.render_for(request, "harness.html", nav=True, project=request.project.registration.project,
                                          user=request.user, host=request.host, csrf=request.session.csrf, page=page))


def _asked_run(query: str):
    """(run id or None, ) when the query names a run to open; None when it does not."""
    from urllib.parse import parse_qs
    values = parse_qs(query).get("run")
    if not values:
        return None
    return (whole_number(values[0], 1, MAX_ID),)


def tab_ids(request: Request):
    """The tabs the view has, which is all a posted tab may select among."""
    found = section.snapshot(request)
    extra = sorted(archive_handlers.tabs_for(request, found))          # W-H11: a project whose tickets are all in the Archive
    return sorted(set(view.tab_ids(view.all_acts(found, section.viewer_for(request), request.project.registration))) | set(extra))


def _answer(request: Request, app: str, back: str, sentence: str) -> Response:
    """The sentence, shown in the place of the button on the page the press was made from."""
    request.store.put_result(request.session_token, RESULT_KEY + app, sentence, request.now)
    if back == "harness":
        return Response.redirect("/harness/" + request.frame_suffix)
    return Response.redirect(tabs.address(tabs.chosen(request.form.get("tab", ""), tab_ids(request), ""), bool(request.frame_suffix), "harness-" + app,
                                          sub=archive.sub_of(request.form.get(archive.SUB)),
                                          phase=section.phase_of(request, request.form.get("phase", ""))))


def again(request: Request) -> Response:
    """Calls the project's harness webhook once, signed. Behind the form-token and origin check every post has; the
    presser check is here. The project's own job runs the tests and posts the result to /api/harness."""
    if request.host != request.project.registration.qa_host:
        return _not_found(request)
    registration = request.project.registration
    if request.user not in registration.pressers:
        return Response.html(pages.render_for(request, "error.html", project="QA", heading="Forbidden", detail=NOT_A_PRESSER), 403)
    app, back = request.form.get("app", "").strip(), request.form.get("back", "")
    back = back if back in ("view", "harness") else "view"
    if app not in {repo.name for repo in registration.repos}:
        return _answer(request, registration.repos[0].name, back, "That is not an app of this project. Nothing was sent.")
    state = harness.rerun_state(registration, request.project.secrets, True)
    if state["state"] == "absent":
        return _answer(request, app, back, "This project has no harness webhook, so there is nothing to call. Nothing was sent.")
    if state["state"] == "disabled":
        return _answer(request, app, back, state["sentence"] + " Nothing was sent.")
    before = request.store.claim_ask(app, request.now, harness.ASK_AGAIN_S)
    if before is not None:
        return _answer(request, app, back, "Already asked %d seconds ago. Nothing was sent again." % int(request.now - before))
    ask = Ask(registration.project, app, deployed_commits(request).get(app), request.user,
              datetime.fromtimestamp(request.now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    answered = request.app.services.webhook_for(request.project).ask(ask, request.now)
    if not answered.ok:
        request.store.release_ask(app, request.now)
        return _answer(request, app, back, "%s Nothing was run." % answered.problem)
    return _answer(request, app, back, "Asked: the harness webhook took the request. The project's own job runs the tests and posts "
                                       "the result here when it is done; this page does not wait for it.")
