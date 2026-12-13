/* W-J24: a lane's policy is the tooltip on its name. The real view.js, run against the service's own page and fragment
   (tests/js/fixtures/lanes_page.html and lanes_fragment_moved.html, drawn by test_lanes_fixtures.py) in a stand-in document (mini_dom.js).
   Hover and keyboard focus show it by the stylesheet alone; here: a tap or click opens and closes it, Esc hides it, and the poll's redraw
   neither closes it nor is held back by the focus on the name. */
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const dom = require("./mini_dom.js");
const api = require("../../qa/static/view.js");

const FIX = (name) => fs.readFileSync(path.join(__dirname, "fixtures", name), "utf8");
const settle = async () => { for (let i = 0; i < 20; i += 1) await new Promise((resolve) => setImmediate(resolve)); };

function harness() {
  const doc = dom.page(FIX("lanes_page.html"));
  const fetched = [], replaced = [], timers = [];
  const media = { matches: true, listeners: [], addEventListener(type, fn) { this.listeners.push(fn); } };
  const answers = {
    version: () => ({ status: 200, body: JSON.stringify({ version: "moved", ages: 6000000, heard: "Heard.", board_ok: true, signed_in: true }) }),
    board: () => ({ status: 200, body: FIX("lanes_fragment_moved.html") }),
  };
  const location = { pathname: "/", search: "?tab=p-p1", hash: "" };
  const win = {
    document: doc, location,
    history: { replaceState: (s, t, url) => { replaced.push(url); const at = url.indexOf("?"); location.search = at >= 0 ? url.slice(at).split("#")[0] : ""; } },
    DOMParser: dom.DOMParser, URLSearchParams,
    matchMedia: (query) => { media.query = query; return media; },
    setTimeout: (fn, ms) => { const one = { fn, ms, cleared: false }; timers.push(one); return one; },
    clearTimeout: (one) => { if (one) one.cleared = true; },
    scrollBy: () => {}, addEventListener: () => {},
    fetch: (url) => {
      fetched.push(url);
      const which = url.startsWith("/view/version") ? "version" : url.startsWith("/view/board") ? "board" : "other";
      const answer = answers[which] ? answers[which](url) : { status: 200, body: "" };
      return Promise.resolve({ ok: answer.status < 300, status: answer.status, redirected: false, url,
                               json: () => Promise.resolve(JSON.parse(answer.body)), text: () => Promise.resolve(answer.body) });
    },
  };
  win.parent = win;
  api.start(win, doc);
  return { doc, win, fetched, replaced, timers };
}

const board = (doc) => doc.querySelectorAll("[data-qa-board]").filter((one) => one.getAttribute("data-qa-board") === "p-p1")[0];
const name = (doc, lane) => board(doc).querySelectorAll("button[data-qa-lane-name]").filter((one) => one.getAttribute("data-qa-lane-name") === lane)[0];
const card = (doc, id) => doc.querySelectorAll("li[data-qa-card]").filter((one) => one.getAttribute("data-qa-card") === "t-" + id)[0];
const article = (doc, id) => doc.querySelectorAll("article[data-qa-card-of]").filter((one) => one.getAttribute("data-qa-card-of") === "t-" + id)[0];
const click = (doc, el) => { el.dispatchEvent({ type: "pointerdown", target: el, button: 0 }); const event = { type: "click", target: el, button: 0 }; el.dispatchEvent(event); return event; };
const key = (doc, which) => { const event = { type: "keydown", key: which, target: doc.activeElement || doc.body }; (doc.activeElement || doc.body).dispatchEvent(event); return event; };
const poll = async (h) => { h.timers.filter((one) => !one.cleared && one.ms === 20000).slice(-1)[0].fn(); await settle(); };
const expanded = (doc, lane) => name(doc, lane).getAttribute("aria-expanded");

test("every lane's name is a button described by its tooltip, closed", () => {
  const h = harness();
  const names = board(h.doc).querySelectorAll("button[data-qa-lane-name]");
  assert.equal(h.doc.querySelectorAll("button[data-qa-lane-name]").length, 6 * h.doc.querySelectorAll("[data-qa-board]").length);
  assert.deepEqual(names.map((one) => one.getAttribute("data-qa-lane-name")), ["backlog", "todo", "in_progress", "in_review", "blocked", "done"]);
  for (const one of names) {
    const tip = h.doc.getElementById(one.getAttribute("aria-describedby"));
    assert.ok(tip && tip.getAttribute("role") === "tooltip");
    assert.equal(one.getAttribute("aria-expanded"), "false");
  }
});

test("a tap opens the tooltip and a second closes it; one open at a time; a tap elsewhere closes it", () => {
  const h = harness();
  click(h.doc, name(h.doc, "backlog"));
  assert.equal(expanded(h.doc, "backlog"), "true");
  click(h.doc, name(h.doc, "backlog"));
  assert.equal(expanded(h.doc, "backlog"), "false");
  click(h.doc, name(h.doc, "backlog"));
  click(h.doc, name(h.doc, "done"));
  assert.equal(expanded(h.doc, "backlog"), "false");
  assert.equal(expanded(h.doc, "done"), "true");
  click(h.doc, h.doc.getElementById(name(h.doc, "done").getAttribute("aria-describedby")));     // on the tooltip itself: it stays
  assert.equal(expanded(h.doc, "done"), "true");
  click(h.doc, h.doc.querySelectorAll(".qa-board-count")[0]);
  assert.equal(expanded(h.doc, "done"), "false");
});

test("Esc hides it where he is, the focus left on the name, until he leaves the name", () => {
  const h = harness();
  const one = name(h.doc, "in_review");
  one.focus();
  click(h.doc, one);
  const event = key(h.doc, "Escape");
  assert.ok(event.defaultPrevented);
  assert.ok(one.hasAttribute("data-qa-hushed"));
  assert.equal(one.getAttribute("aria-expanded"), "false");
  assert.equal(h.doc.activeElement, one);
  name(h.doc, "blocked").focus();                                  // he leaves it: shown again on his next visit
  assert.ok(!one.hasAttribute("data-qa-hushed"));
});

test("Esc that hid a tooltip leaves an open card's panel open; the next Esc closes the panel", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  await settle();
  assert.ok(article(h.doc, "ACM-1").hasAttribute("data-qa-open-card"));
  const one = name(h.doc, "blocked");
  click(h.doc, one);                                              // a pointer's click on the name: the panel stays
  assert.ok(article(h.doc, "ACM-1").hasAttribute("data-qa-open-card"));
  assert.equal(one.getAttribute("aria-expanded"), "true");
  one.focus();
  key(h.doc, "Escape");
  assert.ok(article(h.doc, "ACM-1").hasAttribute("data-qa-open-card"));
  assert.ok(one.hasAttribute("data-qa-hushed"));
  key(h.doc, "Escape");
  assert.ok(!article(h.doc, "ACM-1").hasAttribute("data-qa-open-card"));
});

test("the poll draws the board under the focus on a name, the focus back on the same name, its tooltip still open, and asks no more", async () => {
  const h = harness();
  const one = name(h.doc, "in_progress");
  one.focus();
  click(h.doc, one);
  await poll(h);
  const again = name(h.doc, "in_progress");
  assert.notEqual(again, one);                                      // drawn again, not held back
  assert.equal(h.doc.querySelectorAll("[data-qa-newer]").length, 0);
  assert.equal(h.doc.activeElement, again);
  assert.equal(again.getAttribute("aria-expanded"), "true");
  assert.ok(card(h.doc, "ACM-45"));                                // the moved board's own card
  // Asked again with nothing new: the board is not drawn again (the open tooltip is no part of what the page compares).
  h.fetched.length = 0;
  await poll(h);
  assert.equal(name(h.doc, "in_progress"), again);
  assert.equal(h.doc.activeElement, again);
});

test("a tooltip hidden by Esc stays hidden through the poll's redraw", async () => {
  const h = harness();
  const one = name(h.doc, "todo");
  one.focus();
  key(h.doc, "Escape");
  assert.ok(one.hasAttribute("data-qa-hushed"));
  await poll(h);
  const again = name(h.doc, "todo");
  assert.notEqual(again, one);
  assert.ok(again.hasAttribute("data-qa-hushed"));
  assert.equal(h.doc.activeElement, again);
});
