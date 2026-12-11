"""The try harness's browser helper: a signed-in page of a try run in Chromium, through the run's TLS front on its made-up https host.

Playwright is not a dependency of the service: it is imported here, lazily, and nothing of the service imports this file. Run it with a
Python of your own that has Playwright (`pip install playwright`), and an installed Chromium that it only reads: the browsers directory
is `browsers=` or `PLAYWRIGHT_BROWSERS_PATH`; nothing is installed into it or cleaned from it. Each page has a profile directory of its
own under the run's directory (<dir>/browser/).

    from trybrowser import TryBrowser
    with TryBrowser("/path/to/run") as browser:
        opened = browser.open("north", user="presser")          # script on, not framed
        opened.page.get_by_role("button", name="QA complete").first.click()
        opened.hide(); opened.show()                             # a hidden tab, emulated
        opened.shot("after-press")                               # <dir>/shots/after-press.png
        opened.press("NTH-1", "QA complete"); opened.note("NTH-3", "a note"); opened.notify("NTH-3")
        opened.tickets(); opened.count_tickets()                 # what a person sees, hidden panes left out
        opened.chat("What is waiting?")                          # the board chat's answer as drawn
        opened.covered_on_tab()                                  # W-J21: buttons Tab lands on that something covers

`open(project, user="presser" | "viewer", script=True, framed=False, path="/")`: `framed` opens the project's made-up dev page
(dev.<project>.example.test, served by the front), opens the bubble and signs in inside its frame; `opened.view` is then that frame and
`opened.page` the dev page. Headless Chromium never changes `visibilityState` by itself: `hide()` and `show()` emulate it (the
document's `visibilityState` and `hidden`, and a `visibilitychange` event), and say so in the page's console.
The selectors are few and by role or label: the sign-in form's two labelled fields and its button, and the bubble's link ("Open the QA view")."""
from __future__ import annotations

import itertools
import json
import os
import re
from typing import Any, Optional

# Installed before any script of the page runs: `window.__tryVisibility("hidden" | "visible")` sets what the document says and fires
# the event, as a browser does when a tab is hidden or shown.
VISIBILITY = """
(() => {
  let state = "visible";
  Object.defineProperty(Document.prototype, "visibilityState", { configurable: true, get() { return state; } });
  Object.defineProperty(Document.prototype, "hidden", { configurable: true, get() { return state === "hidden"; } });
  window.__tryVisibility = (next) => {
    state = next;
    console.log("try harness: visibilityState emulated as " + next);
    document.dispatchEvent(new Event("visibilitychange"));
  };
})();
"""


def whole_identifier(identifier: str):
    """A pattern that matches a ticket's identifier as a whole word, never a longer one it begins (NTH-4 in NTH-418)."""
    return re.compile(r"(?<![A-Za-z0-9-])%s(?![A-Za-z0-9])" % re.escape(identifier))


class NoBrowser(Exception):
    pass


# Playwright's driver: one per process (a second one in the same thread is refused), shared by every TryBrowser, stopped with the last.
_driver = {"playwright": None, "users": 0}


def _playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise NoBrowser("the browser helper needs Playwright, which the service does not install: in a virtual environment of your own, "
                        "`pip install playwright`, then run this with that environment's Python") from None
    return sync_playwright


class Opened:
    def __init__(self, browser: "TryBrowser", context, page, view):
        self.browser, self.context, self.page, self.view = browser, context, page, view
        self.closed = False

    def _frames(self):
        return [self.page] + ([self.view] if self.view is not self.page else [])

    def hide(self) -> None:
        for one in self._frames():
            one.evaluate("window.__tryVisibility('hidden')")

    def show(self) -> None:
        for one in self._frames():
            one.evaluate("window.__tryVisibility('visible')")

    def shot(self, name: str, full_page: bool = True) -> str:
        path = os.path.join(self.browser.dir, "shots", name + ".png")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.page.screenshot(path=path, full_page=full_page)
        return path

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.context.close()

    # --- what a person sees and presses, by role and name; hidden panes and closed folds stay in the DOM and are left out ---

    @staticmethod
    def visible(locator) -> list:
        """The elements of `locator` a person can see now (a tab's hidden panel, the other sub-tab, a closed overlay are left out)."""
        return [one for one in locator.all() if one.is_visible()]

    def count_visible(self, locator) -> int:
        """How many elements of `locator` a person can see: whatever the locator matches (all visible articles include the New
        Ticket box, which is an article with no identifier); for tickets, count_tickets()."""
        return len(self.visible(locator))

    def count_tickets(self) -> int:
        """How many tickets are shown now: len(tickets())."""
        return len(self.tickets())

    def chat(self, text: str, within_ms: int = 30000) -> str:
        """Opens the board chat's panel (if closed), asks `text`, and waits until the answer has stopped growing for 1.5 s (or
        `within_ms`); the conversation's last entry as drawn: its speaker's label and the answer ("Chat An answer, in two pieces.")."""
        page = self.view
        panel = page.get_by_role("dialog", name="Ask about the board")
        if not panel.is_visible():
            page.get_by_role("button", name="Ask about the board").click()
        panel.get_by_role("textbox").fill(text)
        log = panel.get_by_role("log")
        before = log.inner_text()
        panel.get_by_role("button", name="Ask", exact=True).click()
        last, steady, waited = None, 0, 0
        while waited < within_ms and steady < 1500:
            page.wait_for_timeout(250)
            waited += 250
            now = log.inner_text()
            steady = steady + 250 if now == last and now != before else 0
            last = now
        entries = log.locator(":scope > *")
        return " ".join(entries.nth(entries.count() - 1).inner_text().split()) if entries.count() else ""

    def tickets(self) -> list:
        """The identifiers of the tickets shown now, in order: the first identifier in each visible article (one with none, such as
        the New Ticket box, is left out). On the six-lane board (W-J5, wide) a person sees cards, and a section only while its card
        is open: there, the identifiers of the cards shown, in the lanes' order."""
        cards = self.visible(self.view.locator("li[data-qa-card] a.qa-card-id"))
        if cards:
            return [one.inner_text().strip() for one in cards]
        found = (re.search(r"\b[A-Z][A-Z0-9]*-\d+\b", one.inner_text()) for one in self.visible(self.view.get_by_role("article")))
        return [one.group(0) for one in found if one]

    def ticket(self, identifier: str):
        """The visible article of one ticket (waiting, planning or archived)."""
        found = self.visible(self.view.get_by_role("article").filter(has_text=identifier))
        if not found:
            lanes = bool(self.visible(self.view.locator("li[data-qa-card]")))
            raise NoBrowser("no ticket %s is shown now (%s)" % (identifier, "on the six-lane board a ticket's section is shown only "
                            "while its card is open: open_card(%r) first" % identifier if lanes else "is its tab or sub-tab the one on view?"))
        return found[0]

    def card(self, identifier: str):
        """W-J5: the visible card of one ticket on the six-lane board, found by its WHOLE identifier (NTH-4 is never NTH-418)."""
        cards = self.view.locator("li[data-qa-card]").filter(has=self.view.locator("a.qa-card-id", has_text=whole_identifier(identifier)))
        found = self.visible(cards)
        if not found:
            raise NoBrowser("no card %s is shown now (is the window wide, and its tab the one on view?)" % identifier)
        return found[0]

    def card_button(self, identifier: str, name: str):
        """W-J5: a card's own button (Start, Accept), by its name. "Open to try" and "Open to answer" are links: open_card."""
        found = self.card(identifier).get_by_role("button", name=name, exact=True)
        if found.count() == 0:
            raise NoBrowser("the card %s has no button %r (Open to try and Open to answer are links: open_card(%r))" % (identifier, name, identifier))
        return found.first

    def open_card(self, identifier: str, wait_ms: int = 300):
        """Opens a card as a person does, by its identifier; the open section (the panel)."""
        self.card(identifier).locator("a.qa-card-id").click()
        self.view.wait_for_timeout(wait_ms)
        return self.view.locator("article[data-qa-open-card]")

    def show_tab(self, name: str) -> None:
        """Shows a tab of the view by its name as drawn (e.g. "App", "Planning"), as a person clicks it."""
        self.view.get_by_role("link", name=name).first.click()

    def show_archive(self) -> None:
        self.view.get_by_role("link", name="Archive").first.click()

    def note(self, identifier: str, text: str) -> None:
        """Types a note in the ticket's note box."""
        self.ticket(identifier).get_by_role("textbox").first.fill(text)

    def press(self, identifier: str, button: str, wait_ms: int = 2000) -> str:
        """Clicks the ticket's button of that name (QA complete, Accept, Save note, Notify the team, Send to team, ...); the ticket's
        text afterwards. Waits with the page's own timer: `time.sleep` would hold Playwright's callbacks."""
        exact = {"exact": True} if isinstance(button, str) else {}      # a compiled pattern matches as it says
        self.ticket(identifier).get_by_role("button", name=button, **exact).click()
        self.view.wait_for_timeout(wait_ms)
        return " ".join(self.ticket(identifier).inner_text().split())

    def notify(self, identifier: str, wait_ms: int = 2000) -> str:
        return self.press(identifier, re.compile(r"^Notify the team"), wait_ms)      # its name carries the count of notes

    def send_to_team(self, identifier: str, wait_ms: int = 2000) -> str:
        return self.press(identifier, "Send to team", wait_ms)

    def covered_on_tab(self, presses: int = 500) -> list:
        """W-J21: Tabs through the page as a person does and, wherever the focus lands on a button (or a link drawn as one), asks the
        page what is at its centre (`elementFromPoint`): the ones under something else (the chat button, the foot bar), as "<label>
        under <class of what covers it>". [] when none is."""
        found = []
        for _ in range(presses):
            self.view.keyboard.press("Tab")
            said = self.view.evaluate("""() => {
              const e = document.activeElement;
              if (!e || !e.matches('button, a.qa-btn, input[type=submit]') || e.closest('.qa-chat')) return null;
              const r = e.getClientRects()[0] || e.getBoundingClientRect();
              const at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
              return at === e || e.contains(at) ? '' : (e.innerText || e.value || '').trim() + ' under ' + (at ? at.className || at.tagName : 'nothing');
            }""")
            if said:
                found.append(said)
        return found

    def wait(self, ms: int) -> None:
        """Waits on the page's timer (never `time.sleep`, which holds Playwright's callbacks and the page's own timers)."""
        self.view.wait_for_timeout(ms)


def fresh_profile(run_dir: str, label: str) -> str:
    """A profile directory no earlier open of this run used (<run>/browser/<label>-<n>), so a new page is never signed in already."""
    for number in itertools.count(1):
        path = os.path.join(run_dir, "browser", "%s-%d" % (label, number))
        if not os.path.exists(path):
            return path


class TryBrowser:
    def __init__(self, run_dir: str, browsers: Optional[str] = None, headless: bool = True):
        self.dir = os.path.realpath(run_dir)
        with open(os.path.join(self.dir, "run.json"), encoding="utf-8") as handle:
            self.info = json.load(handle)
        with open(self.info["users"], encoding="utf-8") as handle:
            self.users = json.load(handle)
        if not self.info["front"]:
            raise NoBrowser("this run was started with --no-front: a browser needs the TLS front (start a run without --no-front)")
        browsers = browsers or os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
        if not browsers or not os.path.isdir(browsers):
            raise NoBrowser("say where an installed Chromium is: browsers=<dir> or PLAYWRIGHT_BROWSERS_PATH=<dir>, a directory that "
                            "`playwright install chromium` filled (it is only read). None was given, or %r is no directory" % browsers)
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = browsers
        self.headless = headless
        if _driver["playwright"] is None:
            _driver["playwright"] = _playwright()().start()
        _driver["users"] += 1
        self._driver = _driver["playwright"]
        self._opened = []

    def __enter__(self) -> "TryBrowser":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def url(self, project: str, path: str = "/") -> str:
        return "https://%s%s" % (self.info["projects"][project]["qa_host"], path)

    def open(self, project: str = "north", user: str = "presser", script: bool = True, framed: bool = False, path: str = "/",
             viewport: Any = None, profile: Optional[str] = None) -> Opened:
        """`profile`: a profile directory to use again (an earlier `opened.profile`), signed in or not; by default a fresh one."""
        if framed and not script:
            raise NoBrowser("a framed view is opened from the bubble, which is a script: open it with script on")
        label = "%s-%s-%s%s" % (project, user, "script" if script else "noscript", "-framed" if framed else "")
        profile = profile or fresh_profile(self.dir, label)
        context = self._driver.chromium.launch_persistent_context(
            # The full Chromium build, headless as asked: the headless shell draws no animation frames on some machines, so no click
            # ever finds its element "stable".
            profile, channel="chromium", headless=self.headless, ignore_https_errors=True, java_script_enabled=script,
            viewport=viewport or {"width": 1200, "height": 1000},
            args=["--host-resolver-rules=MAP *.example.test 127.0.0.1:%d" % self.info["ports"]["front"]])
        context.add_init_script(VISIBILITY)
        page = context.pages[0] if context.pages else context.new_page()
        password = self.users[project][user]
        if framed:
            page.goto("https://%s/" % self.info["projects"][project]["dev_host"])
            page.get_by_role("link", name="Open the QA view").click()
            frame = None
            for _ in range(100):
                frame = next((one for one in page.frames if "frame=1" in one.url and self.info["projects"][project]["qa_host"] in one.url), None)
                if frame is not None:
                    break
                page.wait_for_timeout(100)
            if frame is None:
                context.close()
                raise NoBrowser("the bubble opened no frame of the QA view on the dev page of %s" % project)
            frame.wait_for_load_state()
            self._sign_in(frame, user, password)
            view = frame
        else:
            page.goto(self.url(project, "/signin"))
            self._sign_in(page, user, password)
            if path != "/":
                page.goto(self.url(project, path))
            view = page
        opened = Opened(self, context, page, view)
        opened.profile = profile
        self._opened.append(opened)
        return opened

    @staticmethod
    def _sign_in(where, user: str, password: str) -> None:
        """Signs in on the form shown; a page already signed in (a reused profile) shows none, and is left as it is."""
        where.wait_for_load_state()
        if where.get_by_label("Username").count() == 0:
            if where.get_by_role("button", name="Sign out").count() == 0:
                raise NoBrowser("signing %s in: the page shows neither the sign-in form nor Sign out" % user)
            return
        where.get_by_label("Username").fill(user)
        where.get_by_label("Password").fill(password)
        where.get_by_role("button", name="Sign in").click()
        try:
            where.get_by_label("Password").wait_for(state="detached", timeout=15000)
        except Exception as error:          # Playwright's TimeoutError: said in words, with what it said
            raise NoBrowser("signing %s in did not work: the sign-in form was still there after 15 s (%s)" % (user, type(error).__name__))
        where.wait_for_load_state()

    def close(self) -> None:
        for one in self._opened:
            one.close()
        _driver["users"] -= 1
        if _driver["users"] == 0:
            _driver["playwright"], playwright = None, _driver["playwright"]
            playwright.stop()
