/* W-J5: the six-lane board. The real view.js, run against the service's own page, fragments and answers (tests/js/fixtures/lanes_*,
   drawn by the service: test_lanes_fixtures.py checks they still are) in a stand-in document (mini_dom.js). The width is a stand-in
   matchMedia the test turns; layout itself (which part CSS shows) is the browser's and is tried in the real-browser pass. */
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const dom = require("./mini_dom.js");
const api = require("../../qa/static/view.js");

const FIX = (name) => fs.readFileSync(path.join(__dirname, "fixtures", name), "utf8");
const settle = async () => { for (let i = 0; i < 20; i += 1) await new Promise((resolve) => setImmediate(resolve)); };

class FieldsOf {
  constructor(form) {
    this.items = form.querySelectorAll("input, textarea").filter((one) => one.name && !((one.type === "checkbox" || one.type === "radio") && !one.checked))
      .map((one) => [one.name, one.value]);
  }
  append(name, value) { this.items.push([name, value]); }
  [Symbol.iterator]() { return this.items[Symbol.iterator](); }
}

function harness(options = {}) {
  const doc = dom.page(options.html || FIX("lanes_page.html"));
  const fetched = [], replaced = [], timers = [];
  const media = { matches: options.wide !== false, listeners: [], addEventListener(type, fn) { this.listeners.push(fn); } };
  const answers = {
    version: () => ({ status: 200, body: JSON.stringify({ version: "moved", ages: 6000000, heard: "Heard.", board_ok: true, signed_in: true }) }),
    board: () => ({ status: 200, body: FIX("lanes_fragment_moved.html") }),
    post: () => ({ status: 200, body: FIX("lanes_answer_accept.html") }),
  };
  const win = {
    document: doc, location: { search: "?tab=p-p1" }, history: { replaceState: (s, t, url) => replaced.push(url) },
    DOMParser: dom.DOMParser, FormData: FieldsOf, URLSearchParams,
    matchMedia: (query) => { media.query = query; return media; },
    setTimeout: (fn, ms) => { const one = { fn, ms, cleared: false }; timers.push(one); return one; },
    clearTimeout: (one) => { if (one) one.cleared = true; },
    scrollBy: () => {}, addEventListener: () => {},
    fetch: (url, init) => {
      fetched.push([url, init && init.body]);
      const which = url.startsWith("/view/version") ? "version" : url.startsWith("/view/board") ? "board" : init && init.method === "POST" ? "post" : "other";
      if (!answers[which]) return Promise.resolve({ ok: true, status: 200, text: () => Promise.resolve("") });
      const answer = answers[which]();
      return Promise.resolve({ ok: answer.status < 300, status: answer.status, redirected: false, url,
                               json: () => Promise.resolve(JSON.parse(answer.body)), text: () => Promise.resolve(answer.body) });
    },
  };
  win.parent = win;
  api.start(win, doc);
  return { doc, win, fetched, replaced, media, answers, timers };
}

const card = (doc, id) => doc.querySelectorAll("li[data-qa-card]").filter((one) => one.getAttribute("data-qa-card") === "t-" + id)[0];
const article = (doc, id) => doc.querySelectorAll("article[data-qa-card-of]").filter((one) => one.getAttribute("data-qa-card-of") === "t-" + id)[0];
const click = (doc, el) => { const event = { type: "click", target: el, button: 0 }; el.dispatchEvent(event); return event; };
const turn = async (h, wide) => { h.media.matches = wide; h.media.listeners.forEach((fn) => fn({ matches: wide })); await settle(); };

test("the board names the width it is drawn from, and the page asks matchMedia for it", () => {
  const h = harness();
  assert.equal(h.media.query, "(min-width: 1100px)");
});

test("wide: a card's Open opens its section in place, in the address, with the focus on Close, and asks nothing", async () => {
  const h = harness();
  const opener = card(h.doc, "ACM-1").querySelector("a.qa-btn");
  assert.equal(opener.textContent, "Open to try");
  const event = click(h.doc, opener);
  await settle();
  assert.ok(event.defaultPrevented);
  assert.ok(article(h.doc, "ACM-1").hasAttribute("data-qa-open-card"));
  assert.deepEqual(h.replaced, ["/?tab=p-p1&card=ACM-1"]);
  assert.equal(h.doc.activeElement, article(h.doc, "ACM-1").querySelector("a[data-qa-card-close]"));
  assert.deepEqual(h.fetched, []);
});

test("one card is open at a time; what was typed in the first stays in its box", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  h.doc.getElementById("note-t-ACM-1").value = "typed in the first";
  click(h.doc, card(h.doc, "ACM-2").querySelector("a[data-qa-card-open]"));
  await settle();
  assert.equal(h.doc.querySelectorAll("article[data-qa-open-card]").length, 1);
  assert.ok(article(h.doc, "ACM-2").hasAttribute("data-qa-open-card"));
  assert.equal(h.doc.getElementById("note-t-ACM-1").value, "typed in the first");
});

test("Esc and Close close the card, the focus back on the card and the address without it", async () => {
  for (const how of ["escape", "close"]) {
    const h = harness();
    click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
    if (how === "escape") h.doc.dispatchEvent({ type: "keydown", key: "Escape", target: h.doc.body });
    else assert.ok(click(h.doc, article(h.doc, "ACM-1").querySelector("a[data-qa-card-close]")).defaultPrevented);
    await settle();
    assert.equal(h.doc.querySelectorAll("article[data-qa-open-card]").length, 0, how);
    assert.equal(h.replaced[h.replaced.length - 1], "/?tab=p-p1", how);
    assert.equal(h.doc.activeElement, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"), how);
  }
});

test("narrow: a card's link is left to the browser, and nothing opens over anything", async () => {
  const h = harness({ wide: false });
  const event = click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  h.doc.dispatchEvent({ type: "keydown", key: "Escape", target: h.doc.body });
  await settle();
  assert.ok(!event.defaultPrevented);
  assert.equal(h.doc.querySelectorAll("article[data-qa-open-card]").length, 0);
});

test("Accept from the card posts the section's own form, and the card then says what the press did, with the focus on it", async () => {
  const h = harness();
  const button = card(h.doc, "ACM-2").querySelector("button[data-qa-card-press]");
  const form = h.doc.getElementById(button.getAttribute("form"));
  assert.equal(form.closest(".qa-acts").getAttribute("id"), "acts-t-ACM-2");
  const event = click(h.doc, button);
  assert.ok(!event.defaultPrevented);
  h.doc.dispatchEvent({ type: "submit", target: form, submitter: button });
  assert.ok(button.disabled);                                    // on its way: not pressed twice
  await settle();
  const [url, body] = h.fetched[0];
  assert.equal(url, "/press");
  const sent = new URLSearchParams(body);
  assert.equal(sent.get("kind"), "accept");
  assert.equal(sent.get("ticket"), "id-2");
  assert.equal(h.fetched.length, 1);
  const act = card(h.doc, "ACM-2").querySelector("[data-qa-card-act]");
  assert.match(act.textContent, /Accept, pressed by alice/);
  assert.equal(act.querySelector("button"), null);
  assert.ok(act.contains(h.doc.activeElement));
});

test("with text typed in the section's box, the card's press opens the card instead of pressing", async () => {
  const h = harness();
  h.doc.getElementById("note-t-ACM-2").value = "a note to go with it";
  const event = click(h.doc, card(h.doc, "ACM-2").querySelector("button[data-qa-card-press]"));
  await settle();
  assert.ok(event.defaultPrevented);
  assert.ok(article(h.doc, "ACM-2").hasAttribute("data-qa-open-card"));
  assert.deepEqual(h.fetched, []);
});

test("narrowed with the focus on a card, it goes to that ticket's section; widened in a section, that section is the open card", async () => {
  const h = harness();
  card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]").focus();
  await turn(h, false);
  assert.equal(h.doc.activeElement, article(h.doc, "ACM-1").querySelector("h3 a"));
  h.doc.getElementById("note-t-ACM-2").focus();
  await turn(h, true);
  assert.ok(article(h.doc, "ACM-2").hasAttribute("data-qa-open-card"));
  assert.equal(h.doc.activeElement, h.doc.getElementById("note-t-ACM-2"));   // the focus stays where he is
});

test("self-refresh: the board is drawn again in place and what the cards did is said once", async () => {
  const h = harness();
  const ask = h.timers.filter((one) => !one.cleared && one.ms === 20000).slice(-1)[0];
  ask.fn();
  await settle();
  assert.ok(h.fetched.some(([url]) => url.startsWith("/view/board")));
  assert.equal(card(h.doc, "ACM-43"), undefined);
  assert.ok(card(h.doc, "ACM-45"));
  const lanes = h.doc.querySelector('[data-qa-board="p-p1"]').querySelectorAll("section.qa-lane");
  assert.ok(lanes[4].querySelectorAll("li[data-qa-card]").some((one) => one.getAttribute("data-qa-card") === "t-ACM-41"));
  await settle();
  assert.equal(h.doc.querySelector("[data-qa-said]").textContent, "1 ticket arrived, 1 left and 1 changed.");
});

test("self-refresh: nothing of the board is drawn under his focus on a card, nor an open card's section", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  card(h.doc, "ACM-43").querySelector("a").focus();
  const before = h.doc.querySelector('[data-qa-board="p-p1"]');
  h.timers.filter((one) => !one.cleared && one.ms === 20000).slice(-1)[0].fn();
  await settle();
  assert.ok(card(h.doc, "ACM-43"), "the board is held while the focus is on a card");
  assert.ok(before.hasAttribute("data-qa-newer"));
  assert.ok(article(h.doc, "ACM-1").hasAttribute("data-qa-open-card"));
});

test("the card's part drawn again (its hidden section's block redrawn) keeps what the press said and the focus resting on it", async () => {
  const h = harness();
  const button = card(h.doc, "ACM-2").querySelector("button[data-qa-card-press]");
  h.doc.dispatchEvent({ type: "submit", target: h.doc.getElementById(button.getAttribute("form")), submitter: button });
  await settle();
  const said = card(h.doc, "ACM-2").querySelector(".qa-card-said");
  assert.equal(h.doc.activeElement, said);
  // the block drawn again without the sentence (as the refresh's fragment draws it)
  const block = h.doc.getElementById("acts-t-ACM-2");
  const again = block.cloneNode(true);
  again.querySelectorAll(".qa-card-said").forEach((one) => one.remove());
  block.replaceWith(again);
  api.cardActs(h.doc, again, null);
  const now = card(h.doc, "ACM-2").querySelector(".qa-card-said");
  assert.ok(now);
  assert.equal(h.doc.activeElement, now);
});

test("Accept from the open card's own section keeps the focus in the section, on what the press said", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-2").querySelector("a[data-qa-card-open]"));
  const block = h.doc.getElementById("acts-t-ACM-2");
  const form = h.doc.getElementById("qa-form-t-ACM-2");
  const button = form.querySelectorAll("button").filter((one) => one.getAttribute("value") === "accept")[0];
  h.doc.dispatchEvent({ type: "submit", target: form, submitter: button });
  await settle();
  assert.ok(!block.isConnected);
  assert.ok(article(h.doc, "ACM-2").contains(h.doc.activeElement));
});

test("W-J9 refactor: a press from the open panel on its way turns off the ticket's card button too, and a failure gives both back", async () => {
  const h = harness();
  let answer;
  h.win.fetch = (url, init) => (init && init.method === "POST" ? new Promise((resolve, reject) => { answer = reject; })
    : Promise.resolve({ ok: true, status: 200, text: () => Promise.resolve("") }));
  click(h.doc, card(h.doc, "ACM-2").querySelector("a[data-qa-card-open]"));
  const onCard = card(h.doc, "ACM-2").querySelector("button[data-qa-card-press]");
  const other = h.doc.querySelectorAll("button[data-qa-card-press]").filter((one) => one !== onCard);
  const form = h.doc.getElementById("qa-form-t-ACM-2");
  const button = form.querySelectorAll("button").filter((one) => one.getAttribute("value") === "accept")[0];
  h.doc.dispatchEvent({ type: "submit", target: form, submitter: button });
  await settle();
  assert.ok(button.disabled);
  assert.ok(onCard.disabled, "the card behind the panel does not offer the press again");
  assert.ok(other.every((one) => !one.disabled));                // another ticket's card is his to press
  answer(new Error("network"));
  await settle();
  assert.ok(!button.disabled);
  assert.ok(!onCard.disabled);
});
