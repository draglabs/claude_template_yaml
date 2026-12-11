"""The bubble: its script, the frame policy, `links`, and the window (the framed pages)."""
import json
import os
import re
import shutil
import subprocess
import unittest

import helpers
from qa.errors import ConfigError
from qa.fakes.services import FakeServices
from qa.handlers import static
from qa.registry import Registry
from qa.wsgi import App

ALPHA, BETA = "qa.alpha.example.test", "qa.beta.example.test"
ORIGIN_A = "https://dev.alpha.example.test"
PW = "alpha password one"
POLICY = "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; style-src-attr 'none'; img-src 'self'; connect-src 'self'; form-action 'self'; frame-src 'none'; base-uri 'none'; object-src 'none'; frame-ancestors %s"   # tightened by W-H6
SIZE_CEILING = 12 * 1024
BODY_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "qa", "static", "bubble.js")
LINKS = [{"label": "Test harness", "url": ORIGIN_A + "/harness"}, {"label": "Deploys", "url": ORIGIN_A + "/deploy?x=1"}]


class AppCase(helpers.Workspace):
    project_changes = {}

    def setUp(self):
        super().setUp()
        self.add_project("alpha", users={"alice": helpers.hash_for(PW)}, **self.project_changes)
        self.add_project("beta")
        self.clock = helpers.Clock()
        self.fake = FakeServices(self.clock)
        self.client = helpers.Client(App(self.load_registry(), self.clock, self.fake.services))

    def token_from(self, response):
        return re.search(r'name="csrf_token" value="([^"]+)"', response.text).group(1)

    def sign_in(self, path="/signin"):
        page = self.client.get(path, ALPHA)
        return self.client.post(path, ALPHA, {"username": "alice", "password": PW, "csrf_token": self.token_from(page)})


def split_script(text):
    """The served script is `(` body `)(` json `);` and the body is the static file."""
    assert text.endswith(");"), text[-20:]
    head, _, tail = text.rpartition(")(")
    return head[1:], tail[:-2]


class ScriptTest(AppCase):
    def test_bubble_js_is_served_without_sign_in_with_the_right_headers(self):
        response = self.client.get("/bubble.js", ALPHA)
        self.assertEqual(response.status, 200)
        self.assertEqual(response.header("Content-Type"), "text/javascript; charset=utf-8")
        self.assertEqual(response.header("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.header("Cache-Control"), "public, max-age=%d" % static.CACHE_SECONDS)
        self.assertLessEqual(static.CACHE_SECONDS, 3600)
        self.assertIsNone(response.header("Set-Cookie"))
        self.assertIsNone(response.header("Access-Control-Allow-Origin"))

    def test_view_js_is_served_the_same_way(self):
        response = self.client.get("/view.js", ALPHA)
        self.assertEqual(response.status, 200)
        self.assertEqual(response.header("Content-Type"), "text/javascript; charset=utf-8")
        self.assertEqual(response.header("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.header("Cache-Control"), "public, max-age=%d" % static.CACHE_SECONDS)

    def test_an_unregistered_host_gets_the_empty_404(self):
        for path in ("/bubble.js", "/view.js"):
            response = self.client.get(path, "qa.gamma.example.test")
            self.assertEqual((response.status, response.body), (404, b""))

    def test_there_is_no_bubble_json(self):
        self.assertEqual(self.client.get("/bubble.json", ALPHA).status, 404)

    def test_the_preamble_carries_only_the_projects_own_origins(self):
        body, config = split_script(self.client.get("/bubble.js", ALPHA).text)
        self.assertEqual(json.loads(config), {"dev_origins": [ORIGIN_A], "release_url": None})
        self.assertNotIn("beta", config)

    def test_two_projects_differ_in_the_preamble_and_not_in_the_body(self):
        a = split_script(self.client.get("/bubble.js", ALPHA).text)
        b = split_script(self.client.get("/bubble.js", BETA).text)
        self.assertEqual(a[0], b[0])
        self.assertNotEqual(a[1], b[1])

    def test_the_static_body_is_small_and_carries_no_project_secret_or_address(self):
        with open(BODY_PATH, "rb") as handle:
            body = handle.read()
        self.assertLess(len(body), SIZE_CEILING)
        text = body.decode("utf-8")
        for needle in ("alpha", "beta", "example.test", *helpers.SECRET_VALUES.values()):
            self.assertNotIn(needle, text)
        self.assertEqual(split_script(self.client.get("/bubble.js", ALPHA).text)[0], text)

    def test_the_etag_follows_the_bytes_and_a_match_answers_304(self):
        first = self.client.get("/bubble.js", ALPHA)
        tag = first.header("ETag")
        self.assertTrue(tag)
        self.assertEqual(self.client.get("/bubble.js", ALPHA).header("ETag"), tag)
        again = self.client.get("/bubble.js", ALPHA, headers={"If-None-Match": tag})
        self.assertEqual((again.status, again.body), (304, b""))
        self.assertEqual(again.header("ETag"), tag)
        self.assertEqual(again.header("Cache-Control"), first.header("Cache-Control"))
        self.assertEqual(self.client.get("/bubble.js", ALPHA, headers={"If-None-Match": '"other"'}).status, 200)
        self.assertNotEqual(self.client.get("/bubble.js", BETA).header("ETag"), tag)

    def test_a_changed_dev_origins_changes_the_etag(self):
        tag = self.client.get("/bubble.js", ALPHA).header("ETag")
        helpers.write_json(os.path.join(self.projects, "alpha.json"),
                           helpers.registration("alpha", dev_origins=[ORIGIN_A, "https://other.alpha.example.test"]), 0o644)
        client = helpers.Client(App(self.load_registry(), self.clock, self.fake.services))
        self.assertNotEqual(client.get("/bubble.js", ALPHA).header("ETag"), tag)

    def test_a_hostile_looking_origin_cannot_leave_the_json(self):
        hostile = ["https://a</script><!--&  .test", "https://ok.test"]
        text = static.bubble_script(hostile, None)
        _, config = split_script(text)
        for bad in ("<", ">", "&", " ", " "):
            self.assertNotIn(bad, config)
        self.assertEqual(json.loads(config)["dev_origins"], hostile)
        self.assertNotIn("</script", text.lower())

    def test_a_weak_etag_from_a_cache_matches_too(self):
        tag = self.client.get("/bubble.js", ALPHA).header("ETag")
        self.assertEqual(self.client.get("/bubble.js", ALPHA, headers={"If-None-Match": "W/" + tag}).status, 304)
        self.assertEqual(self.client.get("/view.js", ALPHA, headers={"If-None-Match": "W/" + self.client.get("/view.js", ALPHA).header("ETag")}).status, 304)


class ScriptSourceTest(unittest.TestCase):
    """What the static scripts may and may not contain; the behaviour is in tests/js."""

    def source(self, name):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "qa", "static", name), encoding="utf-8") as handle:
            return handle.read()

    def test_neither_script_writes_a_style_element_or_attribute(self):
        for name in ("bubble.js", "view.js", "chat.js"):
            text = self.source(name)
            for needle in ('createElement("style")', "createElement('style')", "<style", 'setAttribute("style"',
                           "cssText", "innerHTML", "insertAdjacentHTML"):
                self.assertNotIn(needle, text, name)

    def test_the_bubble_dresses_itself_with_a_constructable_sheet(self):
        text = self.source("bubble.js")
        for needle in ("new win.CSSStyleSheet()", "replaceSync", "adoptedStyleSheets"):
            self.assertIn(needle, text)

    def test_the_panel_is_a_named_dialog_with_a_close_button(self):
        text = self.source("bubble.js")
        for needle in ('"role", "dialog"', "Close the QA view", "aria-label"):
            self.assertIn(needle, text)

    def test_no_path_of_this_machine_is_in_the_repo(self):
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
        try:
            listed = subprocess.run(["git", "ls-files", "-z", "--", "."], cwd=root, capture_output=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("git is not available here, so the tracked files cannot be listed")
        names = [name for name in listed.decode("utf-8").split("\0") if name]
        self.assertTrue(names)
        for name in names:
            if not os.path.isfile(os.path.join(root, name)):
                continue
            with open(os.path.join(root, name), encoding="utf-8", errors="replace") as handle:
                text = handle.read()
            for needle in ("/Us" + "ers/", "/ho" + "me/"):
                self.assertNotIn(needle, text, name)


class FramePolicyTest(AppCase):
    def test_every_response_of_a_registered_host_allows_the_dev_origins_to_frame_it(self):
        self.sign_in()
        for path in ("/bubble.js", "/view.js", "/signin", "/", "/nothing-here", "/healthz"):
            response = self.client.get(path, ALPHA)
            self.assertEqual(response.header("Content-Security-Policy"), POLICY % ORIGIN_A, path)
            self.assertIsNone(response.header("X-Frame-Options"))
        self.assertEqual(self.client.get("/bubble.js", ALPHA, headers={"If-None-Match": "*"}).header("Content-Security-Policy"),
                         POLICY % ORIGIN_A)

    def test_the_policy_allows_the_services_script_and_no_inline_script(self):
        policy = self.client.get("/signin", ALPHA).header("Content-Security-Policy")
        self.assertIn("script-src 'self'", policy)
        script = [part for part in policy.split(";") if part.strip().startswith("script-src")]
        self.assertEqual([part.strip() for part in script], ["script-src 'self'"])       # inline style is allowed (the pages' own <style>); inline script never


class FramedErrorTest(AppCase):
    def test_a_framed_error_page_has_the_frame_shell_and_no_detail_about_the_project(self):
        text = self.client.get("/nothing?frame=1", ALPHA).text
        self.assertIn('data-qa-framed="1"', text)
        self.assertIn('<script src="/view.js" defer></script>', text)
        self.assertIn('data-qa-origins="%s"' % ORIGIN_A, text)

    def test_an_unframed_error_page_has_neither(self):
        text = self.client.get("/nothing", ALPHA).text
        self.assertNotIn("view.js", text)
        self.assertNotIn("data-qa-framed", text)

    def test_a_refused_post_in_the_frame_is_framed_too(self):
        response = self.client.post("/signout?frame=1", ALPHA, {}, origin="https://evil.example.test")
        self.assertEqual(response.status, 403)
        self.assertIn('data-qa-framed="1"', response.text)


class NoOriginsTest(AppCase):
    project_changes = {"dev_origins": []}

    def test_with_no_dev_origins_nothing_may_frame(self):
        response = self.client.get("/bubble.js", ALPHA)
        self.assertEqual(response.header("Content-Security-Policy"), POLICY % "'none'")
        self.assertEqual(json.loads(split_script(response.text)[1])["dev_origins"], [])


class LinksTest(helpers.Workspace):
    def load_with(self, links):
        self.add_project("alpha", links=links)
        return self.load_registry().by_host(ALPHA).registration

    def assertRefused(self, links, *words):
        with self.assertRaises(ConfigError) as caught:
            self.load_with(links)
        message = str(caught.exception)
        self.assertIn("alpha.json", message)
        self.assertIn("links", message)
        for word in words:
            self.assertIn(word, message)
        return message

    def test_links_are_optional_and_kept_in_order(self):
        self.add_project("beta")
        self.assertEqual(self.load_registry().by_host(BETA).registration.links, [])
        registration = self.load_with(LINKS)
        self.assertEqual([(l.label, l.url) for l in registration.links], [(l["label"], l["url"]) for l in LINKS])

    def test_an_address_outside_dev_origins_is_refused_without_quoting_it(self):
        secret = "https://evil.example.test/p?token=SECRET-VALUE"
        message = self.assertRefused([{"label": "x", "url": secret}])
        self.assertNotIn("SECRET-VALUE", message)
        self.assertNotIn("evil", message)

    def test_a_look_alike_address_is_refused(self):
        for url in ("http://dev.alpha.example.test/x", ORIGIN_A + ".evil.test/x", "https://user@dev.alpha.example.test/x",
                    "javascript:alert(1)", "//dev.alpha.example.test/x", ORIGIN_A + "/a b", "https://dev.alpha.example.test:8443/"):
            self.assertRefused([{"label": "x", "url": url}])

    def test_an_unknown_or_missing_key_is_refused(self):
        self.assertRefused([{"label": "x", "url": ORIGIN_A + "/", "icon": "i"}], "icon")
        self.assertRefused([{"label": "x"}], "url")
        self.assertRefused([{"url": ORIGIN_A + "/"}], "label")

    def test_a_label_must_be_text_of_a_sensible_length(self):
        for label in ("", "   ", 5, None, "x" * 200):
            self.assertRefused([{"label": label, "url": ORIGIN_A + "/"}])

    def test_the_shape_of_links_is_checked(self):
        self.assertRefused("harness")
        self.assertRefused(["harness"])


class WindowTest(AppCase):
    project_changes = {"links": LINKS + [{"label": "<img src=x onerror=alert(1)>", "url": ORIGIN_A + "/x"}]}

    def test_the_window_lists_the_services_entry_then_the_links_that_open_in_the_top_window(self):
        self.sign_in()
        text = self.client.get("/", ALPHA).text
        own, first = text.index(">QA view<"), text.index("Test harness")
        self.assertLess(own, first)
        self.assertLess(first, text.index("Deploys"))
        for link in LINKS:
            tag = re.search(r'<a [^>]*href="%s"[^>]*>' % re.escape(link["url"].replace("&", "&amp;")), text)
            self.assertTrue(tag, link)
            self.assertIn('target="_top"', tag.group(0))
            self.assertIn('rel="noopener"', tag.group(0))
        self.assertNotIn("Release Manager", text)

    def test_a_hostile_label_is_escaped(self):
        self.sign_in()
        text = self.client.get("/", ALPHA).text
        self.assertNotIn("<img src=x", text)
        self.assertIn("&lt;img src=x", text)

    def test_not_signed_in_the_framed_address_shows_the_sign_in_and_keeps_the_marker(self):
        response = self.client.get("/?frame=1", ALPHA)
        self.assertEqual((response.status, response.header("Location")), (303, "/signin?frame=1"))
        page = self.client.get("/signin?frame=1", ALPHA)
        self.assertIn('action="/signin?frame=1"', page.text)
        self.assertIn('data-qa-framed="1"', page.text)
        signed = self.sign_in("/signin?frame=1")
        self.assertEqual((signed.status, signed.header("Location")), (303, "/?frame=1"))

    def test_the_marker_is_not_added_to_the_page_opened_directly(self):
        self.assertEqual(self.client.get("/", ALPHA).header("Location"), "/signin")
        page = self.client.get("/signin", ALPHA)
        self.assertIn('action="/signin"', page.text)
        self.assertNotIn("data-qa-framed", page.text)
        self.assertNotIn("view.js", page.text)
        self.assertEqual(self.sign_in().header("Location"), "/")
        self.assertEqual(self.client.get("/?frame=2", ALPHA).status, 200)
        self.assertNotIn("data-qa-framed", self.client.get("/?frame=2", ALPHA).text)

    def test_a_framed_page_names_its_parents_and_loads_the_services_script(self):
        self.sign_in()
        text = self.client.get("/?frame=1", ALPHA).text
        self.assertIn('data-qa-origins="%s"' % ORIGIN_A, text)
        self.assertIn('<script src="/view.js" defer></script>', text)
        self.assertIn('action="/signout?frame=1"', text)

    def test_signing_out_in_the_frame_keeps_the_marker(self):
        self.sign_in()
        page = self.client.get("/?frame=1", ALPHA)
        out = self.client.post("/signout?frame=1", ALPHA, {"csrf_token": self.token_from(page)})
        self.assertEqual((out.status, out.header("Location")), (303, "/signin?frame=1"))

    def test_a_signed_in_visit_to_the_framed_sign_in_goes_to_the_framed_view(self):
        self.sign_in()
        self.assertEqual(self.client.get("/signin?frame=1", ALPHA).header("Location"), "/?frame=1")

    def test_no_page_has_an_inline_script_or_handler(self):
        self.sign_in()
        pages = [self.client.get(p, ALPHA).text for p in ("/", "/?frame=1", "/signin?frame=1", "/nothing")]
        self.client.jars.clear()
        pages.append(self.client.get("/signin", ALPHA).text)
        for text in pages:
            for tag in re.findall(r"<script\b[^>]*>(.*?)</script>", text, re.S):
                self.assertEqual(tag, "")
            for opening in re.findall(r"<script\b[^>]*>", text):
                self.assertIn('src="/view.js"', opening)
            self.assertIsNone(re.search(r"<[^>]*\son[a-z]+=", text))
            self.assertIsNone(re.search(r"javascript:", text))


class FramedLinksTest(AppCase):
    def anchors(self, text):
        return [m.group(0) for m in re.finditer(r"<a\b[^>]*>", text)]

    def leaving(self, text):
        return [a for a in self.anchors(text) if re.search(r'href="https?://', a)]

    def test_framed_no_link_that_leaves_the_qa_host_lacks_a_target(self):
        self.sign_in()
        anchors = self.leaving(self.client.get("/?frame=1", ALPHA).text)
        self.assertTrue(anchors)
        for tag in anchors:
            self.assertRegex(tag, r'target="_(top|blank)"', tag)
            self.assertIn("noopener", tag)

    def test_framed_no_link_of_the_status_page_that_leaves_the_qa_host_lacks_a_target(self):
        self.sign_in()
        anchors = self.leaving(self.client.get("/status?frame=1", ALPHA).text)
        self.assertTrue(anchors)
        for tag in anchors:
            self.assertRegex(tag, r'target="_(top|blank)"', tag)
            self.assertIn("noopener", tag)

    def test_the_link_back_to_the_site_opens_in_the_top_window_when_framed(self):
        self.sign_in()
        framed = self.client.get("/?frame=1", ALPHA).text
        self.assertRegex(framed, r'<a href="%s" target="_top" rel="noopener">Back to the site' % re.escape(ORIGIN_A))

    def test_the_unframed_page_is_unchanged(self):
        self.sign_in()
        self.assertIn('<a href="%s">Back to the site</a>' % ORIGIN_A, self.client.get("/", ALPHA).text)

    def test_links_that_stay_on_the_qa_host_keep_the_marker_when_framed(self):
        self.sign_in()
        text = self.client.get("/?frame=1", ALPHA).text
        for tag in self.anchors(text):
            if tag.startswith('<a href="/settings"'):
                # The settings are never framed (W-H6): the entry opens in the whole tab, so it carries no frame marker.
                self.assertIn('target="_top"', tag)
            elif 'href="/' in tag and 'target="_top"' not in tag:      # W-J7: a link into the view from the window opens the full page
                self.assertIn("?frame=1", tag)


NODE = os.environ.get("QA_NODE") or shutil.which("node")
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "qa", "static")
JS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "js")


@unittest.skipUnless(NODE, "node is not on the path and QA_NODE is not set; the scripts' decision functions are tested with `node --test`")
class ScriptUnderNodeTest(unittest.TestCase):
    def check(self, source):
        result = subprocess.run([NODE, "--check", "--input-type=commonjs", "-"], input=source,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_both_scripts_parse(self):
        with open(os.path.join(STATIC_DIR, "view.js"), encoding="utf-8") as handle:
            self.check(handle.read())
        with open(os.path.join(STATIC_DIR, "bubble.js"), encoding="utf-8") as handle:
            self.check("(" + handle.read() + ")(null);")   # the body is a function expression, as served

    def test_the_decision_functions(self):
        result = subprocess.run([NODE, "--test"] + sorted(os.path.join(JS_DIR, n) for n in os.listdir(JS_DIR) if n.endswith(".test.js")), capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
