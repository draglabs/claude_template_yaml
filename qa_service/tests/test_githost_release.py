import ast
import inspect
import json
import os
import unittest

import helpers
from qa import githost, githost_http
from qa.answer import Deadline
from qa.fakes.transport import FakeTransport
from qa.githost_http import HttpGitHost
from qa.registry import Repo
from qa.transport import Reply, TransportError

READ, RELEASE = "fake-read-token-aaa111", "fake-release-token-bbb222"
SHA = "c" * 40
API = "https://git.example.test/api/v4"
P = API + "/projects/acme%2Fapp"
REPOS = [Repo("app", "acme/app", "App")]


def reply(body, status=200):
    return Reply(status, body if isinstance(body, str) else json.dumps(body))


class HostCase(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.host = HttpGitHost(API, REPOS, {"app": READ}, self.transport, Deadline(10, helpers.Clock()), 5, [READ, RELEASE])

    def get(self, path, body, status=200):
        self.transport.replies[P + path] = reply(body, status)

    def post(self, body, status=201):
        self.transport.write_replies[("POST", P + "/repository/tags")] = reply(body, status)

    def create(self, name="v1.0.0", message="m"):
        return self.host.create_tag("app", name, SHA, message, RELEASE)


class ReadsTest(HostCase):
    def test_the_head_of_a_branch(self):
        self.get("/repository/branches/main", {"name": "main", "commit": {"id": SHA}})
        self.assertEqual(self.host.branch_head("app", "main").value, SHA)
        self.get("/repository/branches/main", {"name": "main", "commit": {"id": "short"}})
        self.assertFalse(self.host.branch_head("app", "main").ok)

    def test_on_a_branch_is_answered_by_the_refs_of_the_commit_never_by_equality_with_the_head(self):
        path = "/repository/commits/%s/refs?type=branch&per_page=100" % SHA
        self.get(path, [{"type": "branch", "name": "feature"}, {"type": "branch", "name": "main"}])
        self.assertTrue(self.host.on_branch("app", SHA, "main").value)
        self.get(path, [{"type": "branch", "name": "feature"}])
        self.assertIs(self.host.on_branch("app", SHA, "main").value, False)
        self.get(path, [{"type": "branch", "name": "b%d" % n} for n in range(100)])
        full = self.host.on_branch("app", SHA, "main")
        self.assertFalse(full.ok)
        self.assertIn("not known", full.problem)
        self.get(path, "nope", 404)
        self.assertFalse(self.host.on_branch("app", SHA, "main").ok)

    def test_tags_are_paged_to_the_end_with_the_commit_each_points_at(self):
        first = [{"name": "v1.%d.0" % n, "commit": {"id": SHA}, "protected": True} for n in range(100)]
        self.get("/repository/tags?per_page=100&page=1", first)
        self.get("/repository/tags?per_page=100&page=2", [{"name": "v2.0.0", "commit": {"id": SHA}, "protected": False}])
        got = self.host.tags("app")
        self.assertEqual(len(got.value), 101)
        self.assertEqual((got.value[-1].name, got.value[-1].commit, got.value[-1].protected), ("v2.0.0", SHA, False))

    def test_a_tag_list_that_does_not_end_within_the_bound_is_not_known_never_partial(self):
        full = [{"name": "v1.%d.0" % n, "commit": {"id": SHA}} for n in range(100)]
        for page in range(1, githost_http.TAG_PAGES_MAX + 2):
            self.get("/repository/tags?per_page=100&page=%d" % page, full)
        got = self.host.tags("app")
        self.assertFalse(got.ok)
        self.assertIn("not known", got.problem)

    def test_one_tag_by_name_present_absent_and_unreadable(self):
        self.get("/repository/tags/v1.0.0", {"name": "v1.0.0", "commit": {"id": SHA}})
        self.assertEqual(self.host.tag("app", "v1.0.0").value.tag.commit, SHA)
        self.get("/repository/tags/v1.0.0", {"message": "404 Tag Not Found"}, 404)
        self.assertIsNone(self.host.tag("app", "v1.0.0").value.tag)
        self.get("/repository/tags/v1.0.0", {}, 500)
        self.assertFalse(self.host.tag("app", "v1.0.0").ok)

    def test_pipelines_of_a_tag(self):
        self.get("/pipelines?ref=v1.0.0&order_by=id&sort=desc&per_page=20",
                 [{"id": 5, "sha": SHA, "status": "running", "web_url": "https://git.example.test/p/5"}])
        got = self.host.pipelines("app", "v1.0.0").value
        self.assertEqual((got[0].id, got[0].sha, got[0].status, got[0].url), (5, SHA, "running", "https://git.example.test/p/5"))

    def test_every_read_carries_the_read_only_token_and_never_the_release_token(self):
        self.get("/repository/branches/main", {"commit": {"id": SHA}})
        self.get("/repository/commits/%s/refs?type=branch&per_page=100" % SHA, [])
        self.get("/repository/tags?per_page=100&page=1", [])
        self.get("/repository/tags/v1.0.0", {}, 404)
        self.get("/pipelines?ref=v1.0.0&order_by=id&sort=desc&per_page=20", [])
        self.host.branch_head("app", "main")
        self.host.on_branch("app", SHA, "main")
        self.host.tags("app")
        self.host.tag("app", "v1.0.0")
        self.host.pipelines("app", "v1.0.0")
        self.assertEqual(len(self.transport.calls), 5)
        for _, headers, _ in self.transport.calls:
            self.assertEqual(headers["PRIVATE-TOKEN"], READ)
        self.assertEqual(self.transport.writes, [])


class CreateTest(HostCase):
    def test_the_tag_is_one_post_with_the_release_token_and_never_the_read_only_one(self):
        self.post({"name": "v1.0.0", "commit": {"id": SHA}})
        got = self.create(message="the comment")
        self.assertTrue(got.ok)
        (method, url, headers, body, _), = self.transport.writes
        self.assertEqual((method, url, headers["PRIVATE-TOKEN"]), ("POST", P + "/repository/tags", RELEASE))
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertEqual(json.loads(body), {"tag_name": "v1.0.0", "ref": SHA, "message": "the comment"})
        self.assertEqual(self.transport.calls, [])
        self.assertNotIn(READ, json.dumps(self.transport.writes))

    def test_a_refusal_by_the_host_is_a_refusal_with_its_words_and_no_token(self):
        self.post({"message": "Tag v1.0.0 already exists; %s %s" % (RELEASE, READ)}, 400)
        got = self.create()
        self.assertFalse(got.ok)
        self.assertFalse(got.unknown)
        self.assertEqual(got.status, 400)
        self.assertIn("already exists", got.problem)
        for token in (READ, RELEASE):
            self.assertNotIn(token, got.problem)
        self.post({"message": "You are not allowed to create this tag as it is protected."}, 403)
        self.assertFalse(self.create().unknown)

    def test_no_answer_a_gateway_a_server_error_or_a_body_that_is_no_tag_is_not_known(self):
        for canned in (TransportError(True, "timeout"), TransportError(False, "URLError"), reply("", 502), reply("x", 503),
                       reply("x", 504), reply({}, 500), reply("not json", 201), reply({"name": "other"}, 201), reply([], 201),
                       reply({"name": "v1.0.0", "commit": {"id": "d" * 40}}, 201), reply("", 302), reply("", 200)):
            self.transport.write_replies[("POST", P + "/repository/tags")] = canned
            got = self.create()
            self.assertTrue(got.unknown, canned)
            self.assertFalse(got.ok)

    def test_a_repo_with_no_registration_or_no_token_is_not_asked(self):
        self.assertFalse(self.host.create_tag("ghost", "v1.0.0", SHA, "m", RELEASE).ok)
        self.assertFalse(self.host.create_tag("app", "v1.0.0", SHA, "m", "").ok)
        self.assertFalse(self.host.create_tag("app", "v1.0.0", "short", "m", RELEASE).ok)
        self.assertEqual(self.transport.writes, [])


class SeparationTest(HostCase):
    def test_create_tag_refuses_with_no_request_when_handed_a_read_token_or_nothing(self):
        for token in (READ, ""):
            got = self.host.create_tag("app", "v1.0.0", SHA, "m", token)
            self.assertFalse(got.ok)
            self.assertFalse(got.unknown)
            self.assertNotIn(READ, got.problem)
        self.assertEqual(self.transport.writes, [])

    def test_a_failure_that_proves_nothing_was_sent_is_a_refusal_and_any_other_stays_not_known(self):
        for kind in ("gaierror", "ConnectionRefusedError"):
            self.transport.write_replies[("POST", P + "/repository/tags")] = TransportError(False, kind)
            got = self.create()
            self.assertFalse(got.unknown, kind)
            self.assertIn("nothing was sent", got.problem)
        for canned in (TransportError(True, "timeout"), TransportError(False, "ConnectionResetError"), TransportError(False, "URLError")):
            self.transport.write_replies[("POST", P + "/repository/tags")] = canned
            self.assertTrue(self.create().unknown)

    def test_a_pipelines_link_is_kept_only_when_it_is_an_https_address_on_the_hosts_own_origin(self):
        path = "/pipelines?ref=v1.0.0&order_by=id&sort=desc&per_page=20"
        for url, kept in (("https://git.example.test/p/5", "https://git.example.test/p/5"), ("javascript:alert(1)", ""),
                          ("http://git.example.test/p/5", ""), ("https://evil.example.test/p/5", ""), (None, ""), ("https://git.example.test:8443/p", "")):
            self.get(path, [{"id": 5, "sha": SHA, "status": "running", "web_url": url}])
            self.assertEqual(self.host.pipelines("app", "v1.0.0").value[0].url, kept, url)


class NothingSendsButCreateTagTest(HostCase):
    """The behaviour, which an aliased or getattr call cannot get around: whatever the methods are called, every read is a GET and the
    write is one POST to the tags path."""

    ARGS = {"repo": "app", "base": SHA, "head": "d" * 40, "commit": SHA, "branch": "main", "name": "v1.0.0", "ref": "v1.0.0"}

    def reads(self):
        found = [name for name, func in inspect.getmembers(githost.GitHost, inspect.isfunction) if not name.startswith("_") and name != "create_tag"]
        self.assertGreaterEqual(len(found), 7, found)
        return found

    def call(self, name):
        method = getattr(self.host, name)
        wanted = [p for p in inspect.signature(method).parameters]
        return method(*[self.ARGS[p] for p in wanted])          # a parameter this table lacks is a KeyError: add it here on purpose

    def test_every_read_method_of_the_real_client_sends_only_gets(self):
        self.transport.replies.clear()
        for name in self.reads():
            self.call(name)
        self.assertGreaterEqual(len(self.transport.calls), len(self.reads()))
        self.assertEqual(self.transport.writes, [])
        for url, headers, _ in self.transport.calls:
            self.assertEqual(headers["PRIVATE-TOKEN"], READ)
        # and with answers that make each read go on to a second request (tags are paged)
        self.get("/repository/tags?per_page=100&page=1", [{"name": "v%d.0.0" % n, "commit": {"id": SHA}} for n in range(100)])
        self.host.tags("app")
        self.assertEqual(self.transport.writes, [])

    def test_create_tag_sends_exactly_one_post_to_the_tags_path_and_nothing_else(self):
        self.post({"name": "v1.0.0", "commit": {"id": SHA}})
        self.assertTrue(self.create().ok)
        self.assertEqual([(method, url) for method, url, *_ in self.transport.writes], [("POST", P + "/repository/tags")])
        self.assertEqual(self.transport.calls, [])
        for canned in (TransportError(True, "timeout"), reply("", 502), reply({"message": "no"}, 403)):
            self.transport.writes.clear()
            self.transport.write_replies[("POST", P + "/repository/tags")] = canned
            self.create()
            self.assertEqual([(method, url) for method, url, *_ in self.transport.writes], [("POST", P + "/repository/tags")])
            self.assertEqual(self.transport.calls, [])           # it never reads, and never sends a second time


class OneWriteTest(unittest.TestCase):
    def test_no_call_site_in_the_module_can_send_but_the_one_in_create_tag(self):
        tree = ast.parse(inspect.getsource(githost_http))
        sites = []

        def walk(node, where):
            for child in ast.iter_child_nodes(node):
                here = where + [child.name] if isinstance(child, (ast.FunctionDef, ast.ClassDef)) else where
                if isinstance(child, ast.Call):
                    f = child.func
                    name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
                    if name in ("post", "patch", "put", "delete", "_send", "urlopen", "open", "request", "Request"):
                        sites.append((name, ".".join(where)))
                walk(child, here)
        walk(tree, [])
        self.assertEqual(sites, [("post", "HttpGitHost.create_tag")])
        imports = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)] + [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
        for banned in ("urllib.request", "http.client", "requests", "socket"):
            self.assertNotIn(banned, imports)

    def test_the_interface_has_exactly_one_write_and_it_is_create_tag(self):
        writes = [name for name, _ in inspect.getmembers(githost.GitHost, inspect.isfunction)
                  if name in ("create_tag",) or name.startswith(("post", "put", "patch", "delete", "create", "update", "write"))]
        self.assertEqual(writes, ["create_tag"])

    def test_only_create_tag_can_send_anything_but_a_get_and_only_to_the_tags_path(self):
        tree = ast.parse(inspect.getsource(githost_http))
        sending = {}
        for cls in [node for node in tree.body if isinstance(node, ast.ClassDef)]:
            for func in [node for node in cls.body if isinstance(node, ast.FunctionDef)]:
                for call in ast.walk(func):
                    if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in ("post", "patch", "put", "delete", "_send"):
                        sending.setdefault(func.name, []).append(call.func.attr)
        self.assertEqual(sending, {"create_tag": ["post"]})
        source = inspect.getsource(githost_http.HttpGitHost.create_tag)
        self.assertIn("/repository/tags", source)
        self.assertEqual(inspect.getsource(githost_http).count(".post("), 1)

    def test_only_create_tag_can_reach_a_release_token(self):
        for name, func in inspect.getmembers(githost_http.HttpGitHost, inspect.isfunction):
            if name != "create_tag":
                self.assertNotIn("release", inspect.getsource(func).lower(), name)


if __name__ == "__main__":
    unittest.main()
