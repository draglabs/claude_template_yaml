"""Harness runs: the fixed format a project's job posts, and what the service says about the latest run for a commit.

Decides only: no request, no file, no clock. The format is the specification's (qa-service.md "Harness runs") with
one addition, an optional `app`, because a project has several apps and the format names none.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .answer import Answer
from .errors import ConfigError
from .registry import https_url
from .runs import FAILED, PASSED, RESULTS, SKIPPED, Case, Run, RunDetail, Suite
from .times import parse_time
from .view import NO_RESULT
from .webhook import HARNESS_WEBHOOK_SECRET, SECRET_MIN
from .wellformed import changed_at
from .waiting import how_long

# The caps on one post. A refusal names the one that was exceeded.
MAX_SUITES = 100
MAX_CASES = 1000          # in the whole run
MAX_TITLE = 200
MAX_REASON = 500
MAX_URL = 2000
MAX_SECONDS = 30 * 86400
BODY_MAX_BYTES = 1024 * 1024
# A run may say it started this many seconds ahead of the service's clock, for a build's clock a little fast.
START_SLACK_S = 300

_COMMIT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
NO_COMMIT = "The deployed commit is not known, so no harness result can be matched to it."


def _text(value: Any, what: str, longest: int, required: bool) -> Answer[str]:
    """One line of text: a string without a control character, within its cap."""
    if value is None and not required:
        return Answer(value="")
    if not isinstance(value, str):
        return Answer(problem="%s must be text" % what)
    text = value.strip()
    if required and not text:
        return Answer(problem="%s must not be empty" % what)
    if _CONTROL.search(text):
        return Answer(problem="%s must be one line with no control character" % what)
    if len(text) > longest:
        return Answer(problem="%s is longer than %d characters" % (what, longest))
    return Answer(value=text)


def _case(entry: Any, where: str) -> Answer[Case]:
    if not isinstance(entry, dict):
        return Answer(problem="%s must be an object" % where)
    title = _text(entry.get("title"), "the title of %s" % where, MAX_TITLE, True)
    if not title.ok:
        return Answer(problem=title.problem)
    named = "the case \"%s\"" % title.value
    result = entry.get("result")
    if result not in RESULTS:
        return Answer(problem="the result of %s must be passed, failed or skipped" % named)
    reason = _text(entry.get("reason"), "the reason of %s" % named, MAX_REASON, False)
    if not reason.ok:
        return Answer(problem=reason.problem)
    if result == SKIPPED and not reason.value:
        return Answer(problem="the skipped case \"%s\" must carry a reason" % title.value)
    return Answer(value=Case(title.value, result, reason.value))


def _suite(entry: Any, where: str, room: int) -> Answer[Suite]:
    if not isinstance(entry, dict):
        return Answer(problem="%s must be an object" % where)
    title = _text(entry.get("title"), "the title of %s" % where, MAX_TITLE, True)
    if not title.ok:
        return Answer(problem=title.problem)
    cases = entry.get("cases")
    if not isinstance(cases, list) or not cases:
        return Answer(problem="the cases of the suite \"%s\" must be a list of at least one case" % title.value)
    if len(cases) > room:
        return Answer(problem="the run has more than %d cases" % MAX_CASES)
    found: List[Case] = []
    for index, case in enumerate(cases):
        one = _case(case, "case %d of the suite \"%s\"" % (index + 1, title.value))
        if not one.ok:
            return Answer(problem=one.problem)
        found.append(one.value)
    return Answer(value=Suite(title.value, tuple(found)))


def _app(data: Mapping[str, Any], app_names: Sequence[str]) -> Answer[str]:
    named = data.get("app")
    if named is None:
        if len(app_names) == 1:
            return Answer(value=app_names[0])
        return Answer(problem="this project has several apps, so the run must name one in \"app\" (%s)" % ", ".join(app_names))
    if not isinstance(named, str):
        return Answer(problem="\"app\" must be text")
    if named not in app_names:
        return Answer(problem="this project has no app registered as that name", status=404)
    return Answer(value=named)


def parse_run(text: str, app_names: Sequence[str], now: float) -> Answer[Run]:
    """The posted run, checked against the fixed format. The problem is a clause that follows "The run was refused:".

    `status` is 404 for an app that is not registered; every other fault is a 400. Fields beyond the format are ignored, but a post
    that the cleaning of outside text (wellformed.py) would change anywhere, those fields and the keys included, is refused whole."""
    try:
        data = json.loads(text)
        changed = changed_at(data)
    except (ValueError, RecursionError):
        return Answer(problem="the body was not JSON")
    if changed is not None:
        return Answer(problem="the text at %s is not well-formed: it holds half of a character (a lone surrogate)" % changed)
    if not isinstance(data, dict):
        return Answer(problem="the body was not a JSON object")
    app = _app(data, app_names)
    if not app.ok:
        return app
    commit = data.get("commit")
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        return Answer(problem="\"commit\" must be a full commit id in lower case")
    url = data.get("run_url")
    if not isinstance(url, str) or len(url) > MAX_URL:
        return Answer(problem="\"run_url\" must be an https address of at most %d characters" % MAX_URL)
    try:
        https_url(url, "\"run_url\"")
    except ConfigError:
        return Answer(problem="\"run_url\" must be an https address with a public host name and no user name or password")
    started = parse_time(data.get("started"))
    if started is None:
        return Answer(problem="\"started\" must be a time that exists, such as 2026-12-03T07:00:00Z")
    if started > now + START_SLACK_S:
        return Answer(problem="\"started\" is more than %d minutes ahead of this service's clock" % (START_SLACK_S // 60))
    seconds = data.get("seconds")
    if (isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or (isinstance(seconds, float) and not math.isfinite(seconds))
            or not 0 <= seconds <= MAX_SECONDS):
        return Answer(problem="\"seconds\" must be a number from 0 to %d" % MAX_SECONDS)
    suites = data.get("suites")
    if not isinstance(suites, list) or not suites:
        return Answer(problem="\"suites\" must be a list with at least one suite")
    if len(suites) > MAX_SUITES:
        return Answer(problem="the run has more than %d suites" % MAX_SUITES)
    found: List[Suite] = []
    cases = 0
    for index, entry in enumerate(suites):
        one = _suite(entry, "suite %d" % (index + 1), MAX_CASES - cases)
        if not one.ok:
            return Answer(problem=one.problem)
        cases += len(one.value.cases)
        found.append(one.value)
    return Answer(value=Run(app.value, commit, url, started, seconds, tuple(found)))


# --- what is said about the runs kept ---

# "Run it again" is not sent twice for one app within this many seconds.
ASK_AGAIN_S = 30
HARNESS_WEBHOOK_SECRET_WORDS = ("A webhook secret named harness of at least %d characters must be set on the settings page before this can be asked: "
                                "nothing is sent unsigned." % SECRET_MIN)


def counts_words(passed: int, failed: int, skipped: int) -> str:
    return "Passed %d, failed %d, skipped %d." % (passed, failed, skipped)


def duration_words(seconds: float) -> str:
    whole = int(round(seconds))
    minutes, rest = divmod(whole, 60)
    if not minutes:
        return "%d second%s" % (rest, "" if rest == 1 else "s")
    return "%d minute%s %d second%s" % (minutes, "" if minutes == 1 else "s", rest, "" if rest == 1 else "s")


def tested(commit: Optional[str], found: Optional[RunDetail], now: float) -> Dict[str, Any]:
    """What one app's view and status line say: its latest run for the commit it has deployed, or in words why there is none.

    A commit that is not known matches nothing. A run for another commit is never passed in, so it is never current."""
    if commit is None:
        return {"state": "unknown", "sentence": NO_COMMIT}
    if found is None:
        return {"state": "none", "sentence": NO_RESULT}
    row = found.row
    return {"state": "run", "run_id": row.id, "commit": row.commit, "url": row.run_url,
            "totals": counts_words(row.passed, row.failed, row.skipped),
            "ago": "Ran %s ago." % how_long(now - row.started), "took": "It took %s." % duration_words(row.seconds),
            "suites": [{"title": suite.title, "cases": [{"title": case.title, "result": case.result, "reason": case.reason}
                                                       for case in suite.cases]} for suite in found.suites]}


def status_line(summary: Dict[str, Any], suffix: str = "") -> Dict[str, str]:
    """The status page's words, link and link text for a `tested`: the run's totals, or the sentence the view says."""
    if summary["state"] == "run":
        return {"words": "%s %s" % (summary["totals"], summary["ago"]), "url": summary["url"], "label": "The run"}
    if summary["state"] == "unknown":
        return {"words": summary["sentence"], "url": "/harness/" + suffix, "label": "Every harness run"}
    return {"words": summary["sentence"], "url": "", "label": ""}


def rerun_state(registration: Any, secrets: Any, is_presser: bool) -> Dict[str, str]:
    """Whether "Run it again" is drawn: absent with no webhook or for a user who may not press, disabled with no
    secret to sign with, else ready. Never ready without the secret: nothing is called unsigned."""
    if not registration.harness_webhook or not is_presser:
        return {"state": "absent"}
    if len(secrets.webhook_secrets.get(HARNESS_WEBHOOK_SECRET, "")) < SECRET_MIN:
        return {"state": "disabled", "sentence": HARNESS_WEBHOOK_SECRET_WORDS}
    return {"state": "ready"}


def run_label(row: Any, deployed: Optional[str], latest_id: Optional[int]) -> str:
    """How a listed run stands to what is deployed now."""
    if deployed is None:
        return "Not matched: the deployed commit is not known."
    if row.commit != deployed:
        return "Not the deployed commit."
    return "The run shown on the view." if row.id == latest_id else "An earlier run of the deployed commit."
