"""The page's own content-security policy is the second guard: every page allows only what the service itself serves.

For each kind of page the test fetches the response, parses the HTML it carries and checks that everything the page loads, runs, posts to or
frames fits the policy sent with it. A policy that is looser than the page needs, or a page that needs more than the policy gives, fails here.
"""
import os
import re
import unittest
from html.parser import HTMLParser
from urllib.parse import urlsplit

import helpers  # noqa: F401
import release_case as rc
import test_view_page as tv
from qa import wsgi
from qa.fakes.services import FakeServices

DEV_ORIGIN = "https://dev.alpha.example.test"
STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qa", "static")
# What every page may do: nothing, but what the service serves itself.
EXPECTED = ("default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; style-src-attr 'none'; img-src 'self'; connect-src 'self'; "
            "form-action 'self'; frame-src 'none'; base-uri 'none'; object-src 'none'; frame-ancestors %s")


def directives(policy):
    found = {}
    for part in policy.split(";"):
        words = part.split()
        if words:
            assert words[0] not in found, "directive twice: " + words[0]
            found[words[0]] = words[1:]
    return found


FALLBACK = {"script-src-elem": "script-src", "style-src-elem": "style-src", "style-src-attr": "style-src", "frame-src": "child-src", "child-src": "default-src",
            "img-src": "default-src", "connect-src": "default-src", "script-src": "default-src", "style-src": "default-src", "font-src": "default-src",
            "media-src": "default-src", "object-src": "default-src", "manifest-src": "default-src", "worker-src": "default-src"}


def allows(policy, directive, address, page_origin):
    """Whether `policy` lets a page at `page_origin` load `address` for `directive`; "inline" asks about inline script or style."""
    table = directives(policy)
    name = directive
    while name not in table and name in FALLBACK:
        name = FALLBACK[name]
    values = table.get(name)
    if values is None:
        return True              # no directive and nothing to fall back on: allowed (form-action, base-uri and frame-ancestors have no fallback)
    if address == "inline":
        return "'unsafe-inline'" in values
    if values == ["'none'"]:
        return False
    absolute = urlsplit(address)
    if address.startswith("//"):
        absolute = urlsplit(urlsplit(page_origin).scheme + ":" + address)
    elif not absolute.scheme:
        absolute = urlsplit(page_origin + (address if address.startswith("/") else "/" + address))
    origin = "%s://%s" % (absolute.scheme, absolute.netloc)
    for value in values:
        if value == "'self'" and origin == page_origin:
            return True
        if value == "*" or value.rstrip("/") == origin:
            return True
        if value.endswith(":") and absolute.scheme + ":" == value:
            return True
    return False


class Collect(HTMLParser):
    """Every thing a page loads or runs, as (directive, address); an inline script or style as (directive, "inline")."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.uses = []
        self.styles = 0
        self.element = None
        self.forms = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.element = tag
        if tag == "script":
            self.uses.append(("script-src", a["src"] if "src" in a else "inline"))
        elif tag == "style":
            self.uses.append(("style-src", "inline"))
        elif tag == "link":
            self.uses.append(("style-src" if "stylesheet" in (a.get("rel") or "") else "img-src", a.get("href", "")))
        elif tag in ("img", "source", "video", "audio", "track", "input") and a.get("src"):
            self.uses.append(("img-src", a["src"]))
        elif tag in ("iframe", "frame", "embed", "object"):
            self.uses.append(("frame-src" if tag != "object" and tag != "embed" else "object-src", a.get("src") or a.get("data") or "inline"))
        elif tag == "base":
            self.uses.append(("base-uri", a.get("href", "")))
        elif tag == "form":
            self.forms.append(a.get("action", ""))
            self.uses.append(("form-action", a.get("action", "")))
        elif tag == "meta" and (a.get("http-equiv") or "").lower() == "refresh":
            self.uses.append(("meta-refresh", a.get("content", "")))
        if "style" in a:
            self.uses.append(("style-src-attr", "inline"))
        if "srcset" in a:
            self.uses.append(("img-src", a["srcset"]))
        for name in a:
            if name.startswith("on"):
                self.uses.append(("script-src", "inline"))
        if tag == "button" and a.get("formaction"):
            self.uses.append(("form-action", a["formaction"]))


class PolicyCase(rc.ReleaseCase):
    def setUp(self):
        super().setUp()
        self.board.project_names = {"p1": "App"}
        self.board.rows_by_label = {"label-1": [tv.row(1, (tv.L1,))], "label-2": []}
        self.board.comments_by_issue = {"id-1": [tv.comment("## What to try\ntry [a](https://a.example.test/) ![i](https://a.example.test/i.png) <img src=https://evil.example.test/x>")]}

    def check(self, response, path, expect_framing):
        self.assertEqual(len(response.all_headers("Content-Security-Policy")), 1, path)      # one header, never a second beside it
        policy = response.header("Content-Security-Policy")
        self.assertIsNotNone(policy, path)
        self.assertEqual(policy, EXPECTED % expect_framing, path)
        if "text/html" not in (response.header("Content-Type") or ""):
            return policy
        page = Collect()
        page.feed(response.text)
        origin = "https://" + rc.QA
        for directive, address in page.uses:
            self.assertNotIn(directive, ("meta-refresh", "base-uri"), (path, address))
            if directive == "style-src-attr":
                self.fail("%s: a style attribute (%r); the policy forbids them" % (path, address))
            self.assertTrue(allows(policy, directive, address, origin), "%s: %s %r is not allowed by %s" % (path, directive, address, policy))
        return policy


class PageKindsTest(PolicyCase):
    def test_the_signed_out_sign_in_page(self):
        self.client.jars.clear()
        self.check(self.client.get("/signin", rc.QA), "/signin", DEV_ORIGIN)

    def test_the_view(self):
        self.check(self.client.get("/", rc.QA), "/", DEV_ORIGIN)

    def test_the_framed_view(self):
        response = self.client.get("/?frame=1", rc.QA)
        self.assertIn('data-qa-framed="1"', response.text)
        self.check(response, "/?frame=1", DEV_ORIGIN)

    def test_a_section_answer_in_place(self):
        self.client.get("/", rc.QA)                       # the first open keeps the list the section is drawn from
        response = self.client.get("/section?key=t-ACM-1", rc.QA)
        self.assertEqual(response.status, 200)
        self.check(response, "/section", DEV_ORIGIN)

    def test_status(self):
        self.check(self.client.get("/status", rc.QA), "/status", DEV_ORIGIN)

    def test_harness(self):
        self.check(self.client.get("/harness/", rc.QA), "/harness/", DEV_ORIGIN)

    def test_settings_is_never_framed_with_or_without_frame_1_in_any_method_or_state(self):
        for path in ("/settings", "/settings?frame=1", "/settings/", "/settings?x=1&frame=1", "/settings/nothing-here", "/settings?frame=1&tab=p-1"):
            response = self.client.get(path, rc.QA)
            self.check(response, path, "'none'")
        self.assertEqual(self.client.get("/settings", rc.QA).status, 200)
        self.assertEqual(self.client.get("/settings?frame=1", rc.QA).status, 200)
        refused = self.client.post("/settings/secret", rc.QA, {"kind": "app_token", "value": "x", "csrf_token": "wrong"})
        self.assertEqual(refused.status, 403)
        self.check(refused, "POST /settings/secret refused", "'none'")
        self.check(self.client.post("/settings/secret?frame=1", rc.QA, {"csrf_token": "wrong"}), "POST ?frame=1", "'none'")
        self.client.jars.clear()
        self.check(self.client.get("/settings?frame=1", rc.QA), "signed out", "'none'")

    def test_the_view_is_still_framable_by_the_dev_origin(self):
        self.check(self.client.get("/?frame=1", rc.QA), "/?frame=1", DEV_ORIGIN)
        self.check(self.client.get("/", rc.QA), "/", DEV_ORIGIN)

    def test_the_release_manager_is_never_framed(self):
        for path in ("/release", "/release/", "/release?frame=1"):
            response = self.client.get(path, rc.QA)
            self.assertEqual(response.status, 200, path)
            self.check(response, path, "'none'")
        self.assertIn("<form", self.client.get("/release", rc.QA).text)

    def test_the_error_pages(self):
        self.check(self.client.get("/nothing-here", rc.QA), "404", DEV_ORIGIN)
        refused = self.client.post("/note", rc.QA, {"csrf_token": "wrong", "ticket": "id-1", "round": "1", "note": "x"})
        self.assertEqual(refused.status, 403)
        self.check(refused, "403", DEV_ORIGIN)
        self.check(self.client.get("/release/nothing", rc.QA), "404 release", "'none'")

    def test_a_500_page(self):
        os.chmod(self.secrets, 0o755)                      # a loosened secrets directory stops the service answering: a 500
        self.addCleanup(os.chmod, self.secrets, 0o700)
        response = self.client.get("/", rc.QA)
        self.assertEqual(response.status, 500)
        self.check(response, "500", DEV_ORIGIN)

    def test_the_static_responses(self):
        for path in ("/view.js", "/bubble.js", "/healthz"):
            response = self.client.get(path, rc.QA)
            self.assertEqual(response.status, 200, path)
            self.assertEqual(len(response.all_headers("Content-Security-Policy")), 1, path)
            self.assertEqual(response.header("Content-Security-Policy"), EXPECTED % DEV_ORIGIN, path)

    def test_no_page_may_load_more_than_the_service_gives_it(self):
        """The checker rejects what it is there to reject."""
        policy = EXPECTED % DEV_ORIGIN
        origin = "https://" + rc.QA
        self.assertFalse(allows(policy, "img-src", "https://evil.example.test/x.png", origin))
        self.assertFalse(allows(policy, "script-src", "inline", origin))
        self.assertFalse(allows(policy, "script-src", "https://evil.example.test/x.js", origin))
        self.assertFalse(allows(policy, "frame-src", "https://evil.example.test/", origin))
        self.assertFalse(allows(policy, "connect-src", "https://evil.example.test/", origin))
        self.assertFalse(allows(policy, "script-src", "//evil.example.test/x.js", origin))
        self.assertFalse(allows(policy, "img-src", "data:image/png;base64,AA", origin))
        self.assertTrue(allows(policy, "script-src", "/view.js", origin))
        self.assertTrue(allows(policy, "connect-src", "/section?key=x", origin))
        self.assertTrue(allows(policy, "img-src", "/favicon.ico", origin))
        self.assertTrue(allows(policy, "style-src", "inline", origin))
        self.assertFalse(allows(policy, "style-src-attr", "inline", origin))


class WhatThePagesRenderCannotLoadTest(PolicyCase):
    def test_markdown_in_a_ticket_draws_nothing_the_policy_would_stop(self):
        text = self.client.get("/", rc.QA).text
        self.assertNotIn("<img", text)
        self.check(self.client.get("/", rc.QA), "/", DEV_ORIGIN)

    def test_every_template_of_the_service_has_no_style_attribute_script_or_remote_address(self):
        folder = os.path.join(STATIC, "..", "templates")
        for name in sorted(os.listdir(folder)):
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                body = handle.read()
            self.assertIsNone(re.search(r"\sstyle\s*=", body), name)
            self.assertIsNone(re.search(r"<script(?![^>]*\ssrc=)", body), name)
            self.assertIsNone(re.search(r"<(img|link|iframe|object|embed|base)\b", body), name)
            self.assertIsNone(re.search(r"\s(on[a-z]+)\s*=", body), name)
            for form in re.findall(r"<form[^>]*>", body):
                self.assertRegex(form, r'action="/', name)
            self.assertIsNone(re.search(r"url\(|@import", body), name)
            for src in re.findall(r"<script[^>]*src=\"([^\"]*)\"", body):
                self.assertTrue(src.startswith("/"), name)


class WhatTheScriptsFetchTest(unittest.TestCase):
    def read(self, name):
        with open(os.path.join(STATIC, name), encoding="utf-8") as handle:
            return handle.read()

    def test_view_js_fetches_only_the_service_and_names_no_other_address(self):
        body = self.read("view.js")
        self.assertIsNone(re.search(r"https?://", re.sub(r"/\*.*?\*/|//[^\n]*", "", body, flags=re.S)))
        calls = re.findall(r"fetch\(([^,)]*)", body)
        self.assertTrue(calls)
        self.assertEqual(sorted(set(calls)), ["deps.sectionUrl(key", "request.url", "url"], calls)
        self.assertIn('"/section?key="', body)                      # sectionUrl is a path on this origin
        # `url` is the refresh's own GET (W-H7): only ever one of its two paths on this origin
        self.assertEqual(sorted(set(re.findall(r'get\("([^"?]*)', body))), ["/view/board", "/view/version"])
        # W-H11: the Archive's own fetches (fetchPage) go only to its two paths on this origin
        self.assertEqual(sorted(set(re.findall(r'"(/archive/[^"?]*)', body))), ["/archive/items", "/archive/rundown"])
        self.assertEqual(sorted(set(re.findall(r'fetchPage\((["/a-zA-Z]*)', body))), ['"/archive/rundown', "itemsUrl", "url"])
        self.assertIsNone(re.search(r"new (WebSocket|EventSource)|sendBeacon|XMLHttpRequest|importScripts|\.src\s*=", body))

    def test_the_request_url_is_the_forms_own_action_and_every_form_action_is_a_path(self):
        self.assertRegex(self.read("view.js"), r"url:\s*form\.action|request\.url|form\.action")
        folder = os.path.join(STATIC, "..", "templates")
        actions = []
        for name in os.listdir(folder):
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                actions += re.findall(r'(?:action|formaction)="([^"]*)"', handle.read())
        self.assertTrue(actions)
        for action in actions:
            self.assertTrue(action.startswith("/"), action)

    def test_chat_js_fetches_only_its_forms_own_path_and_writes_no_markup(self):
        body = self.read("chat.js")
        code = re.sub(r"/\*.*?\*/|//[^\n]*", "", body, flags=re.S)
        self.assertIsNone(re.search(r"https?://", code))
        self.assertEqual(re.findall(r"fetch\(([^,)]*)", body), ['form.getAttribute("action"'])
        self.assertIsNone(re.search(r"new (WebSocket|EventSource)|sendBeacon|XMLHttpRequest|importScripts|\.src\s*=|innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|new Function", code))

    def test_bubble_js_names_only_the_service_origin_it_was_loaded_from(self):
        body = self.read("bubble.js")
        self.assertIsNone(re.search(r"https?://[a-z]", re.sub(r"/\*.*?\*/|//[^\n]*", "", body, flags=re.S)))
        self.assertIn('origin + "/?frame=1"', body)            # the one frame: the framed view, whose policy lists the dev origin
        self.assertIsNone(re.search(r"fetch\(|XMLHttpRequest|sendBeacon|WebSocket|\.src\s*=\s*(?!\s|origin\b)", body))


class BubbleAndFramingTest(PolicyCase):
    def test_the_framed_view_lists_each_dev_origin_and_nothing_else_may_frame_it(self):
        policy = self.client.get("/?frame=1", rc.QA).header("Content-Security-Policy")
        self.assertEqual(directives(policy)["frame-ancestors"], [DEV_ORIGIN])
        self.assertEqual(directives(policy)["frame-src"], ["'none'"])

    def test_bubble_js_is_loadable_from_a_dev_origin_as_before(self):
        response = self.client.get("/bubble.js", rc.QA)
        names = sorted({name.lower() for name, _ in response.headers})
        self.assertEqual(names, ["cache-control", "content-length", "content-security-policy", "content-type", "etag", "referrer-policy", "x-content-type-options"])
        self.assertTrue(response.header("Content-Type").startswith("text/javascript"))
        self.assertNotIn("cross-origin-resource-policy", names)       # nothing that would stop a page on another origin running it
        self.assertNotIn("x-frame-options", names)
        self.assertEqual(response.header("X-Content-Type-Options"), "nosniff")
        self.assertIn(DEV_ORIGIN, response.text)                       # the bubble's own configuration names the dev origin it draws on

    def test_the_policy_is_not_a_restriction_on_the_page_that_runs_bubble_js(self):
        policy = self.client.get("/bubble.js", rc.QA).header("Content-Security-Policy")
        self.assertEqual(policy, EXPECTED % DEV_ORIGIN)   # it governs only what this response itself would load (a script response loads nothing)


class ChatPageKindsTest(PolicyCase):
    """The board chat's responses (W-H5), with a chat key: the view and window that draw it, its script, a streamed
    answer, a one-sentence refusal, and the settings page's chat part. The same one policy; nothing it loads comes from elsewhere."""

    def setUp(self):
        super().setUp()
        response = self.client.post("/settings/secret", rc.QA, {"kind": "chat_key", "value": "fake-chat-key-for-the-policy-1",
                                                               "csrf_token": self.csrf()})
        self.assertEqual(response.status, 200)

    def test_the_view_and_the_window_with_the_chat(self):
        for path in ("/", "/?frame=1"):
            response = self.client.get(path, rc.QA)
            self.assertIn("data-qa-chat", response.text)
            self.check(response, path, DEV_ORIGIN)

    def test_the_chat_script_and_answers(self):
        self.check(self.client.get("/chat.js", rc.QA), "/chat.js", DEV_ORIGIN)
        form = {"csrf_token": self.csrf(), "conversation": '[{"role": "user", "content": "hi"}]'}
        answered = self.client.post("/chat", rc.QA, form)
        self.assertEqual(answered.status, 200)
        self.check(answered, "/chat streamed", DEV_ORIGIN)
        refused = self.client.post("/chat", rc.QA, dict(form, conversation="[]"))
        self.assertEqual(refused.status, 400)
        self.check(refused, "/chat refused", DEV_ORIGIN)
        self.check(self.client.post("/chat", rc.QA, dict(form, csrf_token="wrong")), "/chat gate", DEV_ORIGIN)

    def test_the_settings_page_with_the_chat_part_is_never_framed(self):
        self.check(self.client.get("/settings", rc.QA), "/settings", "'none'")
        self.check(self.client.post("/settings/chat-ceiling", rc.QA, {"ceiling": "9", "csrf_token": self.csrf()}), "ceiling", "'none'")


class SelfRefreshKindsTest(PolicyCase):
    """The open view keeping itself current (W-H7), with its switch on: the view and window that carry it, the poll's JSON, the part of
    the view it draws again, and both signed out. The same one policy; what the fragment draws loads nothing from elsewhere."""

    def setUp(self):
        super().setUp()
        self.registry.by_host(rc.QA).store.set_switch("self-refresh", True)
        self.client.get("/", rc.QA)                       # the first open keeps the list the fragment is drawn from

    def test_the_view_the_window_the_poll_and_the_fragment(self):
        for path in ("/", "/?frame=1", "/view/version", "/view/board", "/view/board?tab=planning&frame=1"):
            response = self.client.get(path, rc.QA)
            self.assertEqual(response.status, 200, path)
            self.check(response, path, DEV_ORIGIN)
        self.assertIn("data-qa-fragment", self.client.get("/view/board", rc.QA).text)

    def test_signed_out(self):
        self.client.jars.clear()
        for path in ("/view/version", "/view/board"):
            response = self.client.get(path, rc.QA)
            self.assertEqual(response.status, 401, path)
            self.check(response, path + " signed out", DEV_ORIGIN)


class ArchiveKindsTest(PolicyCase):
    """W-H11, the Archive, with its switch on: the view with an Archive open, its first ten and its next ten, a rundown being read and
    read, a note's answer in place, and both of its addresses signed out. The same one policy; nothing it draws loads from elsewhere."""

    def setUp(self):
        super().setUp()
        import test_archive as ta
        store = self.registry.by_host(rc.QA).store
        store.set_switch("archive", True)
        store.set_switch("self-refresh", True)
        self.board.rows_by_status = {"done": [ta.closed(number) for number in range(101, 125)]}
        self.board.comments_by_issue["id-124"] = [ta.rundown("## Rundown\n[a](https://a.example.test/) ![i](https://a.example.test/i.png) <img src=x>")]
        self.client.get("/?tab=p-p1&sub=archive", rc.QA)
        self.fake.run_behind()

    def test_the_archive_its_parts_and_a_note_answered_in_place(self):
        for path in ("/?tab=p-p1&sub=archive", "/?frame=1&tab=p-p1&sub=archive&open=ACM-124", "/archive/items?tab=p-p1",
                     "/archive/items?tab=p-p1&after=a-ACM-115&count=10&frame=1", "/archive/rundown?ticket=id-124"):
            response = self.client.get(path, rc.QA)
            self.assertEqual(response.status, 200, path)
            self.check(response, path, DEV_ORIGIN)
        self.fake.run_behind()
        self.check(self.client.get("/archive/rundown?ticket=id-124", rc.QA), "rundown read", DEV_ORIGIN)
        answer = self.client.post("/note", rc.QA, {"ticket": "id-124", "round": "archive", "note": "n", "do": "save", "csrf_token": self.csrf()},
                                  headers={"X-Qa-Block": "1"})
        self.assertIn('id="acts-a-ACM-124"', answer.text)
        self.check(answer, "note in place", DEV_ORIGIN)

    def test_signed_out(self):
        self.client.jars.clear()
        for path in ("/archive/items?tab=p-p1", "/archive/rundown?ticket=id-124"):
            response = self.client.get(path, rc.QA)
            self.assertEqual(response.status, 401, path)
            self.check(response, path + " signed out", DEV_ORIGIN)


class OnePolicyTest(unittest.TestCase):
    def test_the_policy_is_built_in_one_place_from_the_framing_origins(self):
        self.assertEqual(wsgi.content_security_policy("'none'"), EXPECTED % "'none'")
        self.assertEqual(wsgi.content_security_policy("https://a.example.test https://b.example.test"),
                         EXPECTED % "https://a.example.test https://b.example.test")


if __name__ == "__main__":
    unittest.main()


class HeldPressAndFinishTest(unittest.TestCase):
    """W-H4: the held-press section, the comment-only line, the Finish paragraph and button, the held finish, and the `/finish`
    answer itself are within the policy: the same header as the view, no style attribute, no inline script, nothing loaded."""

    def make(self):
        import test_slow_press_last as last
        case = last.FinishCase("run")
        case.setUp()
        self.addCleanup(case.tearDown)
        return case, last

    def within(self, case, response, path):
        view_policy = case.client.get("/", "qa.alpha.example.test").header("Content-Security-Policy")
        self.assertEqual(len(response.all_headers("Content-Security-Policy")), 1, path)
        policy = response.header("Content-Security-Policy")
        self.assertEqual(policy, view_policy, path)
        page = Collect()
        page.feed(response.text)
        for directive, address in page.uses:
            self.assertNotIn(directive, ("meta-refresh", "base-uri", "style-src-attr"), (path, address))
            self.assertTrue(allows(policy, directive, address, "https://qa.alpha.example.test"), (path, directive, address))

    def test_every_response_of_a_held_press_and_its_finish(self):
        case, last = self.make()
        case.page()
        case.save(note="carried")
        case.slow(10 ** 9, 10 ** 9)                                       # the board never applies it: held
        held = case.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertIn('data-qa-pending="held"', held.text)
        self.within(case, held, "/press held")
        self.within(case, case.client.get("/section?key=t-ACM-1&held=1", "qa.alpha.example.test"), "/section held")
        case, _ = self.make()
        case.stuck()
        self.within(case, case.client.get("/", "qa.alpha.example.test"), "/ comment only")
        case.clock.now = case.seen() + 600
        offered = case.client.get("/", "qa.alpha.example.test")
        self.assertIn("Finish this press</button>", offered.text)
        self.within(case, offered, "/ finish offered")
        case.board.slow = (0, 10 ** 9)
        answer = case.finish()
        self.assertIn("A finish of this press was sent", answer.text)
        self.within(case, answer, "/finish held")
        case.clock.forward(130)
        case.board.slow = (0, 1)
        done = case.finish()
        self.assertIn("Finished", done.text)
        self.within(case, done, "/finish answered")
        plain = case.post("/finish", ticket="id-1", round="1")            # without script: the redirect back
        self.assertIn(plain.status, (302, 303))
        self.assertEqual(len(plain.all_headers("Content-Security-Policy")), 1)
