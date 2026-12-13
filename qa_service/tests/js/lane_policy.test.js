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
const open = (doc, lane) => name(doc, lane).hasAttribute("data-qa-tip-open");
const zero = async (h) => { h.timers.filter((one) => one.ms === 0 && !one.cleared && !one.ran).forEach((one) => { one.ran = true; one.fn(); }); await settle(); };
// The stand-in document knows no :hover and no :focus-visible (view.js then goes by the focus alone): a test says which holds of an element.
const states = (el, said) => { const matches = el.matches.bind(el); el.matches = (selector) => (selector in said ? said[selector] : matches(selector)); };

test("every lane's name is a button described by its tooltip, closed, in no form, and not said to be collapsed", () => {
  const h = harness();
  const names = board(h.doc).querySelectorAll("button[data-qa-lane-name]");
  assert.equal(h.doc.querySelectorAll("button[data-qa-lane-name]").length, 6 * h.doc.querySelectorAll("[data-qa-board]").length);
  assert.deepEqual(names.map((one) => one.getAttribute("data-qa-lane-name")), ["backlog", "todo", "in_progress", "in_review", "blocked", "done"]);
  for (const one of names) {
    const tip = h.doc.getElementById(one.getAttribute("aria-describedby"));
    assert.ok(tip && tip.getAttribute("role") === "tooltip");
    assert.ok(!one.hasAttribute("data-qa-tip-open"));
    // A tooltip is the name's description (aria-describedby), not a disclosure: no aria-expanded, which a screen reader would read
    // as "collapsed" on every lane's name. And the name presses nothing: a button of no form.
    assert.ok(!one.hasAttribute("aria-expanded"));
    assert.equal(one.getAttribute("type"), "button");
    assert.equal(one.closest("form"), null);
  }
});

test("a tap opens the tooltip and a second closes it; one open at a time; a tap elsewhere closes it", () => {
  const h = harness();
  click(h.doc, name(h.doc, "backlog"));
  assert.ok(open(h.doc, "backlog"));
  click(h.doc, name(h.doc, "backlog"));
  assert.ok(!open(h.doc, "backlog"));
  // Closed where it can be seen: a tapped name keeps its hover on a touch screen (and a clicked one has the pointer on it), which
  // would still show the tooltip, so the second tap hides it as Esc does, until he leaves the name or taps it again.
  assert.ok(name(h.doc, "backlog").hasAttribute("data-qa-hushed"));
  click(h.doc, name(h.doc, "backlog"));
  assert.ok(open(h.doc, "backlog"));
  assert.ok(!name(h.doc, "backlog").hasAttribute("data-qa-hushed"));
  click(h.doc, name(h.doc, "backlog"));
  assert.ok(name(h.doc, "backlog").hasAttribute("data-qa-hushed"));
  click(h.doc, name(h.doc, "done"));                                // a tap elsewhere (a touch screen tells of no pointer leaving)
  assert.ok(!open(h.doc, "backlog"));
  assert.ok(!name(h.doc, "backlog").hasAttribute("data-qa-hushed"));
  assert.ok(open(h.doc, "done"));
  click(h.doc, h.doc.getElementById(name(h.doc, "done").getAttribute("aria-describedby")));     // on the tooltip itself: it stays
  assert.ok(open(h.doc, "done"));
  click(h.doc, h.doc.querySelectorAll(".qa-board-count")[0]);
  assert.ok(!open(h.doc, "done"));
});

test("Esc hides it where he is, the focus left on the name, until he leaves the name", () => {
  const h = harness();
  const one = name(h.doc, "in_review");
  one.focus();
  click(h.doc, one);
  const event = key(h.doc, "Escape");
  assert.ok(event.defaultPrevented);
  assert.ok(one.hasAttribute("data-qa-hushed"));
  assert.ok(!one.hasAttribute("data-qa-tip-open"));
  assert.ok(!one.hasAttribute("aria-expanded"));
  assert.equal(h.doc.activeElement, one);
  name(h.doc, "blocked").focus();                                  // he leaves it: shown again on his next visit
  assert.ok(!one.hasAttribute("data-qa-hushed"));
  // Or he presses the name he hid it on (Enter, a tap): it is open, and shown.
  one.focus();
  key(h.doc, "Escape");
  assert.ok(one.hasAttribute("data-qa-hushed"));
  click(h.doc, one);
  assert.ok(one.hasAttribute("data-qa-tip-open"));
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
  assert.ok(one.hasAttribute("data-qa-tip-open"));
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
  assert.ok(again.hasAttribute("data-qa-tip-open"));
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

test("Esc closes a tooltip he opened and has left without hiding it from his next visit; Esc with none showing is not taken", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  await settle();
  const one = name(h.doc, "blocked");
  click(h.doc, one);                                              // opened by a tap; he is not on the name (no hover, no focus)
  assert.ok(one.hasAttribute("data-qa-tip-open"));
  const first = key(h.doc, "Escape");
  assert.ok(first.defaultPrevented);                              // it hid a tooltip: the panel stays
  assert.ok(!one.hasAttribute("data-qa-tip-open"));
  assert.ok(!one.hasAttribute("data-qa-hushed"), "not hidden from his next hover or focus");
  assert.ok(article(h.doc, "ACM-1").hasAttribute("data-qa-open-card"));
  const second = key(h.doc, "Escape");                            // no tooltip is showing: Esc is the panel's
  assert.ok(!second.defaultPrevented);
  assert.ok(!article(h.doc, "ACM-1").hasAttribute("data-qa-open-card"));
  assert.equal(h.doc.querySelectorAll("[data-qa-hushed]").length, 0);
});

test("Esc hides the tooltip the pointer is on, the name's or the tooltip itself, until the pointer leaves", () => {
  const h = harness();
  const one = name(h.doc, "todo");
  const tip = h.doc.getElementById(one.getAttribute("aria-describedby"));
  states(tip, { ":hover": true });                                // he crossed from the name into the tooltip
  assert.ok(key(h.doc, "Escape").defaultPrevented);
  assert.ok(one.hasAttribute("data-qa-hushed"));
  tip.dispatchEvent({ type: "mouseout", target: tip, relatedTarget: null });
  assert.ok(!one.hasAttribute("data-qa-hushed"));
});

test("a name a click focused is not the keyboard's: hidden by Esc under the pointer, it shows again once the pointer has left", () => {
  const h = harness();
  const one = name(h.doc, "in_review");
  one.focus();                                                     // as a browser focuses a clicked button, with no focus ring
  states(one, { ":focus-visible": false, ":hover": true });
  click(h.doc, one);
  key(h.doc, "Escape");
  assert.ok(one.hasAttribute("data-qa-hushed"));
  one.dispatchEvent({ type: "mouseout", target: one, relatedTarget: null });
  assert.ok(!one.hasAttribute("data-qa-hushed"));
  // The keyboard's (a focus ring): the pointer passing over it does not show it again; leaving it by the keyboard does.
  states(one, { ":focus-visible": true, ":hover": false });
  key(h.doc, "Escape");
  assert.ok(one.hasAttribute("data-qa-hushed"));
  one.dispatchEvent({ type: "mouseout", target: one, relatedTarget: null });
  assert.ok(one.hasAttribute("data-qa-hushed"));
  name(h.doc, "blocked").focus();
  assert.ok(!one.hasAttribute("data-qa-hushed"));
});

test("the focus on a name holds no board back, and a name he was on earlier leaves his own control its hold", async () => {
  const h = harness();
  name(h.doc, "in_review").focus();                               // earlier: on a name
  const accept = card(h.doc, "ACM-2").querySelector("button[data-qa-card-press]");
  accept.focus();                                                 // now: on a card's own button
  await poll(h);
  assert.ok(board(h.doc).hasAttribute("data-qa-newer"), "held back under his control");
  assert.equal(h.doc.activeElement, accept);
  assert.ok(card(h.doc, "ACM-43"), "not drawn");
  // He goes back to a name: the held board is released, drawn, the focus on the same name.
  name(h.doc, "todo").focus();
  await zero(h);
  assert.ok(!board(h.doc).hasAttribute("data-qa-newer"));
  assert.ok(card(h.doc, "ACM-45"));
  assert.equal(h.doc.activeElement, name(h.doc, "todo"));
});

test("text typed in the open panel stays under a poll while the focus is on a name: the board is drawn, the panel is not", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  await settle();
  const box = h.doc.getElementById("note-t-ACM-1");
  box.value = "typed and kept";
  const panel = article(h.doc, "ACM-1");
  name(h.doc, "backlog").focus();
  await poll(h);
  assert.equal(h.doc.getElementById("note-t-ACM-1"), box);
  assert.equal(box.value, "typed and kept");
  assert.equal(article(h.doc, "ACM-1"), panel);
  assert.ok(panel.hasAttribute("data-qa-open-card"));
  assert.ok(card(h.doc, "ACM-45"), "the board is drawn");
  assert.equal(h.doc.activeElement, name(h.doc, "backlog"));
});

test("a board drawn again without the lane whose name had the focus puts the focus on the board's head, never the page", async () => {
  const h = harness();
  const moved = FIX("lanes_fragment_moved.html");
  assert.ok(moved.includes('data-qa-lane-name="todo"'));
  h.win.fetch = ((fetch) => (url, init) => fetch(url, init).then((response) => (url.startsWith("/view/board")
    ? Object.assign(response, { text: () => Promise.resolve(moved.split('data-qa-lane-name="todo"').join('data-qa-lane-name="other"')) }) : response)))(h.win.fetch);
  name(h.doc, "todo").focus();
  await poll(h);
  assert.ok(card(h.doc, "ACM-45"));
  assert.equal(name(h.doc, "todo"), undefined);
  assert.equal(h.doc.activeElement, board(h.doc).querySelector(".qa-board-count"));
});

test("a name hidden by Esc shows again when the pointer enters it afresh, whatever has the focus; a touch's own hover does not", () => {
  const h = harness();
  const one = name(h.doc, "in_review");
  const enter = (pointerType, from) => one.dispatchEvent({ type: "pointerover", target: one, relatedTarget: from || null, pointerType });
  one.focus();                                                     // a mouse's click focused it, and the Esc key gave it the focus ring
  states(one, { ":focus-visible": true, ":hover": true });
  click(h.doc, one);
  key(h.doc, "Escape");
  assert.ok(one.hasAttribute("data-qa-hushed"));                   // hidden while the pointer rests there
  one.dispatchEvent({ type: "mouseout", target: one, relatedTarget: null });
  assert.ok(one.hasAttribute("data-qa-hushed"));                   // the focus is still on it
  enter("mouse", one);                                             // a move within the name is no fresh entry
  assert.ok(one.hasAttribute("data-qa-hushed"));
  enter("mouse");
  assert.ok(!one.hasAttribute("data-qa-hushed"));
  assert.equal(h.doc.activeElement, one);
  // Touch: the second tap's close stays closed under the hover a tap leaves on the name.
  click(h.doc, one);
  click(h.doc, one);
  assert.ok(one.hasAttribute("data-qa-hushed"));
  enter("touch");
  assert.ok(one.hasAttribute("data-qa-hushed"));
});
