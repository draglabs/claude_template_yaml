"""Stand-in transports for the other outside sources, so a try run can read each with its REAL reader (qa/githost_http.py,
qa/appsite_http.py, qa/webhook_http.py), as `--board http` does for the board. Each answers only made-up addresses under example.test;
by default it writes, in the source's own JSON, what the fake of that source holds (so the standard data looks the same in both
modes), and `raw` answers one address with exactly the status and body a QA pass gives (malformed JSON, a lone surrogate as \\ud800).

- git host (`--githost http`): `projects/<group%2Frepo>/merge_requests` from the fake's pull requests (page 1; later pages empty),
  `.../repository/compare` from its count, `projects/<group%2Frepo>` as the project; anything else 404. `raw` is keyed by the path after
  the API root, without its query.
- app sites (`--apps http`): an app's status address (by app and environment) from the fake's status. `raw` is keyed by (app, env).
- webhook (`--webhook http`): the POST to the harness webhook answers 200 with no body, or `raw`'s one (status, body).
"""
from __future__ import annotations

import json
from typing import Any, Dict, Mapping, Optional, Tuple
from urllib.parse import unquote, urlsplit

from qa.transport import Reply, Transport, TransportError

STAND_IN = ".example.test"


def _stand_in(url: str) -> None:
    host = (urlsplit(url).hostname or "").lower()
    if not (url.startswith("https://") and host.endswith(STAND_IN)):
        raise TransportError(False, "NotAStandIn")


def _reply(answer, render) -> Reply:
    if answer is None or not answer.ok:
        return Reply(503, json.dumps({"message": answer.problem if answer is not None else "nothing set"}))
    return Reply(200, json.dumps(render(answer.value)))


class GitTransport(Transport):
    def __init__(self, githost, api_url: str):
        self.githost, self.api = githost, api_url.rstrip("/") + "/"
        self.raw: Dict[str, Tuple[int, str]] = {}

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> Reply:
        _stand_in(url)
        if not url.startswith(self.api):
            return Reply(404, "")
        split = urlsplit(url[len(self.api):])
        if split.path in self.raw:
            status, body = self.raw[split.path]
            return Reply(status, body)
        parts = split.path.split("/")
        if len(parts) < 2 or parts[0] != "projects":
            return Reply(404, "")
        project = unquote(parts[1])
        repo = project.split("/")[-1]
        rest = parts[2:]
        if rest == []:
            return Reply(200, json.dumps({"id": 1, "path_with_namespace": project}))
        if rest == ["merge_requests"]:
            if "page=1" not in split.query.split("&"):
                return Reply(200, "[]")
            states = {"open": "opened", "merged": "merged", "closed": "closed"}
            return _reply(self.githost.pulls.get(repo), lambda pulls: [
                {"iid": one.number, "state": states[one.state], "source_branch": one.branch, "title": one.title,
                 "web_url": one.diff_url[:-len("/diffs")] if one.diff_url.endswith("/diffs") else one.diff_url} for one in pulls])
        if rest == ["repository", "compare"]:
            return _reply(self.githost.ahead.get(repo), lambda ahead: {"commits": [{"id": str(n)} for n in range(ahead.count)],
                                                                         "compare_timeout": ahead.capped})
        return Reply(404, "")

    def post(self, url, headers, body, timeout):
        _stand_in(url)
        return Reply(404, "")

    patch = post


def _status_json(status) -> Dict[str, Any]:
    """A status as an app sends it: dev carries flags and no version, production a version and no flags."""
    data = json.loads(status.to_json())
    if data["environment"] == "production":
        data["flags"] = None
    return data


class AppTransport(Transport):
    def __init__(self, appsite, addresses: Mapping[str, Tuple[str, str]]):
        """`addresses`: status address -> (app, environment), from the registration."""
        self.appsite, self.addresses = appsite, dict(addresses)
        self.raw: Dict[Tuple[str, str], Tuple[int, str]] = {}

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> Reply:
        _stand_in(url)
        found = self.addresses.get(url)
        if found is None:
            return Reply(404, "")
        if found in self.raw:
            status, body = self.raw[found]
            return Reply(status, body)
        answer = self.appsite.statuses.get(found)
        return _reply(answer, _status_json)

    def post(self, url, headers, body, timeout):
        _stand_in(url)
        return Reply(404, "")

    patch = post


class WebhookTransport(Transport):
    def __init__(self, url: str):
        self.url = url
        self.raw: Optional[Tuple[int, str]] = None
        self.asked = 0

    def post(self, url: str, headers: Mapping[str, str], body: str, timeout: float) -> Reply:
        _stand_in(url)
        if url != self.url:
            return Reply(404, "")
        self.asked += 1
        status, text = self.raw if self.raw is not None else (200, "")
        return Reply(status, text)

    def get(self, url, headers, timeout):
        _stand_in(url)
        return Reply(404, "")

    patch = post
