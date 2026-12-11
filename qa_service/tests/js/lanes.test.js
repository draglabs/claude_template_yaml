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
  assert.equal(h.doc.activeElement, article(h.doc, "ACM-1").querySelector("button[data-qa-card-close]"));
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
    else assert.ok(click(h.doc, article(h.doc, "ACM-1").querySelector("button[data-qa-card-close]")).defaultPrevented);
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

test("the bubble's window: wide or not, it is the stacked list: a card's link is the browser's, nothing opens over anything", async () => {
  // W-J16: the window is the page drawn by the same code; the frame's body class is what keeps it the stack at any width.
  const h = harness({ html: FIX("lanes_page_framed.html") });
  assert.ok(h.doc.body.classList.contains("qa-framed"));
  assert.equal(h.media.matches, true);
  const event = click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  h.doc.dispatchEvent({ type: "keydown", key: "Escape", target: h.doc.body });
  await settle();
  assert.ok(!event.defaultPrevented);
  assert.equal(h.doc.querySelectorAll("article[data-qa-open-card]").length, 0);
  assert.deepEqual(h.replaced, []);
});

test("Accept from the card posts the section's own form, and the card then says what the press did, with the focus on it", async () => {
  const h = harness();
  const button = card(h.doc, "ACM-2").querySelector("button[data-qa-card-press]");
  const form = h.doc.getElementById(button.getAttribute("form"));
  assert.equal(form.closest(".qa-acts").getAttribute("id"), "acts-t-ACM-2");
  button.focus();                                                // as a click leaves it: the focus is on the pressed button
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

test("kept current: the board is drawn again in place and what the cards did is said once", async () => {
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

test("kept current: nothing of the board is drawn under his focus on a card, nor an open card's section", async () => {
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

// --- W-J5 fix-1: what QA found ---

const poll = async (h) => { h.timers.filter((one) => !one.cleared && one.ms === 20000).slice(-1)[0].fn(); await settle(); };
const main = (doc) => doc.querySelector("main");
const boardOf = (doc) => doc.querySelector('[data-qa-board="p-p1"]');
const said = (doc) => doc.querySelector("[data-qa-said]").textContent;
const acceptOf = (doc, id) => card(doc, id).querySelector("button[data-qa-card-press]");
const showNewer = (doc) => doc.querySelector("button[data-qa-show-newer]");

test("wide: a card whose own content changed without moving is said as changed, once; one that moved and changed is one", async () => {
  const remark = (html, id) => html.replace(new RegExp('(data-qa-card="t-' + id + '" data-qa-card-mark=")[0-9a-f]+'), "$1feedfeed");
  const lane = FIX("lanes_fragment_lane.html");                    // ACM-2's card moves from Acceptance to QA; nothing else of the board changes
  assert.ok(/data-qa-card="t-ACM-42" data-qa-card-mark="[0-9a-f]+"/.test(lane));
  for (const [body, words] of [
    [lane, "1 ticket changed."],
    [remark(lane, "ACM-42"), "2 tickets changed."],                // another hand changed ACM-42's title too: a team card, its lane the same
    [remark(lane, "ACM-2"), "1 ticket changed."],                  // ACM-2 moved AND says something else: one ticket
  ]) {
    const h = harness();
    h.answers.board = () => ({ status: 200, body });
    await poll(h);
    assert.equal(said(h.doc), words);
  }
});

test("the stacked list (narrow, the bubble's window) says what its sections did, never what cards it does not show did", async () => {
  for (const options of [{ wide: false }, { html: FIX("lanes_page_framed.html") }]) {
    const h = harness(options);                                      // the team's cards move: ACM-41 changes lane, ACM-45 arrives, ACM-43 leaves
    await poll(h);
    assert.ok(card(h.doc, "ACM-45"));                                // the board is kept current under the stack all the same
    assert.equal(said(h.doc), "");
    h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_lane.html") });      // ACM-2's own section changes (back to round 1)
    await poll(h);
    assert.match(said(h.doc), /^1 ticket changed\.$/);
  }
});

test("an answer of an earlier version of the service (put back under this page: no mark of the lanes) is not drawn; the page says to reload and stops", async () => {
  const h = harness();
  h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_moved.html").replace(" data-qa-lanes>", ">") });
  const cards = h.doc.querySelectorAll("li[data-qa-card]").length;
  const before = h.timers.length;
  await poll(h);
  assert.equal(h.doc.querySelectorAll("li[data-qa-card]").length, cards);                     // the board he has is left as it is
  assert.equal(h.doc.querySelectorAll("[data-qa-board]").length, 3);
  assert.match(said(h.doc), /earlier version.*reload this page/);
  assert.equal(h.doc.querySelector("[data-qa-heard]").textContent, "Read earlier; may be old.");       // W-J7: said once, in the foot bar
  assert.equal(h.doc.body.textContent.split("earlier version").length - 1, 1);
  assert.equal(h.timers.slice(before).filter((one) => !one.cleared && one.ms === 20000).length, 0);     // no next ask
});

test("F2: the focused card's own ticket changes lane: the board is held with the foot bar, the focus stays", async () => {
  const h = harness();
  h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_lane.html") });
  const accept = acceptOf(h.doc, "ACM-2");
  accept.focus();
  await poll(h);
  assert.equal(h.doc.activeElement, accept);
  assert.ok(accept.isConnected);
  assert.ok(boardOf(h.doc).hasAttribute("data-qa-newer"));
  assert.match(said(h.doc) + h.doc.querySelector("[data-qa-held]").textContent, /1 ticket is held back while you are in it/);
  // he leaves it: the board is drawn, the card in its new lane with its new button
  h.doc.querySelector("a[data-qa-tab]").focus();
  h.timers.filter((one) => one.ms === 0 && !one.cleared && !one.ran).forEach((one) => { one.ran = true; one.fn(); });
  await settle();
  const lanes = boardOf(h.doc).querySelectorAll("section.qa-lane");
  assert.ok(lanes[3].querySelectorAll("li[data-qa-card]").some((one) => one.getAttribute("data-qa-card") === "t-ACM-2"));
  assert.equal(card(h.doc, "ACM-2").querySelector("[data-qa-card-act] a").textContent, "Open to try");
});

test("F2: the focused card's ticket leaves: held, and Show the newer state puts the focus on the board's head", async () => {
  const h = harness();
  h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_gone.html") });
  const accept = acceptOf(h.doc, "ACM-2");
  accept.focus();
  await poll(h);
  assert.equal(h.doc.activeElement, accept);
  assert.ok(boardOf(h.doc).hasAttribute("data-qa-newer"));
  const button = showNewer(h.doc);
  button.focus();
  click(h.doc, button);
  await settle();
  assert.equal(card(h.doc, "ACM-2"), undefined);
  assert.equal(h.doc.activeElement, boardOf(h.doc).querySelector(".qa-board-count"));
});

test("F2: Esc closes a panel whose ticket has left, the focus on the board's head", async () => {
  const h = harness();
  h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_gone.html") });
  click(h.doc, card(h.doc, "ACM-2").querySelector("a[data-qa-card-open]"));
  await poll(h);
  h.doc.dispatchEvent({ type: "keydown", key: "Escape", target: h.doc.body });
  await settle();
  assert.equal(h.doc.querySelectorAll("article[data-qa-open-card]").length, 0);
  assert.equal(h.doc.activeElement, boardOf(h.doc).querySelector(".qa-board-count"));
});

test("(a) a block drawn again with nothing new for its card leaves the card's part as it is", () => {
  const h = harness();
  const part = card(h.doc, "ACM-2").querySelector("[data-qa-card-act]");
  const block = h.doc.getElementById("acts-t-ACM-2");
  const again = block.cloneNode(true);
  block.replaceWith(again);
  api.cardActs(h.doc, again, null);
  api.cardActs(h.doc, again, null);
  assert.equal(card(h.doc, "ACM-2").querySelector("[data-qa-card-act]"), part);
});

test("W-J16 (a): a failed card press that did land: the card's part drawn again with the press standing drops the failure note", async () => {
  const h = harness();
  const post = flying(h);
  const button = await pressCard(h, "ACM-2");
  post.fail();
  await settle();
  assert.equal(card(h.doc, "ACM-2").querySelectorAll("[data-qa-failed]").length, 1);
  button.blur();             // (a part he is on is drawn when he leaves it: the rule of every card part)
  // The board had it: the section's block is drawn again (the watch, a poll) with the press standing.
  const fresh = new dom.DOMParser().parseFromString(FIX("lanes_answer_accept.html"), "text/html").body.firstElementChild;
  fresh.querySelectorAll(".qa-result").forEach((one) => one.remove());
  fresh.querySelectorAll("template").forEach((one) => (one.content || one).querySelectorAll(".qa-card-said").forEach((said) => said.remove()));
  const block = h.doc.importNode(fresh, true);
  h.doc.getElementById("acts-t-ACM-2").replaceWith(block);
  api.cardActs(h.doc, block, null);
  const part = card(h.doc, "ACM-2").querySelector("[data-qa-card-act]");
  assert.equal(part.querySelectorAll("[data-qa-failed]").length, 0);
  assert.match(part.textContent, /pressed by/);
  assert.ok(button);
});

test("W-J16 (b): Start pressed from the card on a ticket waiting on an open blocker: its waits-for line says so at once", async () => {
  const h = harness({ html: FIX("lanes_start_page.html") });
  h.answers.post = () => ({ status: 200, body: FIX("lanes_start_answer.html") });
  const starts = () => h.doc.querySelectorAll("[data-qa-card-starts]").filter((one) => one.getAttribute("data-qa-card-starts") === "t-ACM-31")[0];
  assert.equal(starts().textContent, "Once started, it begins by itself when that one closes.");
  const button = card(h.doc, "ACM-31").querySelector("button[data-qa-card-press]");
  h.doc.dispatchEvent({ type: "submit", target: h.doc.getElementById(button.getAttribute("form")), submitter: button });
  await settle();
  assert.equal(starts().textContent, "It starts by itself when that one closes.");
  assert.ok(card(h.doc, "ACM-31").contains(starts()));
  assert.match(card(h.doc, "ACM-31").querySelector("[data-qa-card-act]").textContent, /Start/);
});

test("F3: a press from the panel on a ticket that left: the answer is in the panel, with the focus, and the page's top is untouched", async () => {
  const h = harness();
  h.answers.post = () => ({ status: 200, body: FIX("lanes_answer_gone.html") });
  click(h.doc, card(h.doc, "ACM-2").querySelector("a[data-qa-card-open]"));
  const form = h.doc.getElementById("qa-form-t-ACM-2");
  const button = form.querySelectorAll("button").filter((one) => one.getAttribute("value") === "accept")[0];
  const top = h.doc.getElementById("acts-top");
  h.doc.dispatchEvent({ type: "submit", target: form, submitter: button });
  await settle();
  const answer = article(h.doc, "ACM-2").querySelector(".qa-result");
  assert.match(answer.textContent, /That ticket is not in the list this page was drawn from/);
  assert.equal(answer.getAttribute("role"), "status");            // one rule: a sentence of the service's is a status, here as in its section
  assert.equal(h.doc.activeElement, answer);
  assert.equal(h.doc.getElementById("acts-top"), top);
  assert.ok(!/not in the list/.test(top.textContent));
});

test("F3: a press from a card on a ticket that left: the answer is on the card, with the focus", async () => {
  const h = harness();
  h.answers.post = () => ({ status: 200, body: FIX("lanes_answer_gone.html") });
  const button = acceptOf(h.doc, "ACM-2");
  h.doc.dispatchEvent({ type: "submit", target: h.doc.getElementById(button.getAttribute("form")), submitter: button });
  await settle();
  const answer = card(h.doc, "ACM-2").querySelector(".qa-card-said");
  assert.match(answer.textContent, /That ticket is not in the list/);
  assert.equal(h.doc.activeElement, answer);
});

test("F3: narrow, the answer is where today's page draws it", async () => {
  const h = harness({ wide: false });
  h.answers.post = () => ({ status: 200, body: FIX("lanes_answer_gone.html") });
  const form = h.doc.getElementById("qa-form-t-ACM-2");
  const button = form.querySelectorAll("button").filter((one) => one.getAttribute("value") === "accept")[0];
  h.doc.dispatchEvent({ type: "submit", target: form, submitter: button });
  await settle();
  assert.match(h.doc.getElementById("acts-top").textContent, /That ticket is not in the list/);
  assert.equal(h.doc.activeElement, h.doc.getElementById("acts-top").querySelector(".qa-result"));
});

test("(b) widened with a section in hand, the address names the open card; closed, it does not", async () => {
  const h = harness({ wide: false });
  h.doc.getElementById("note-t-ACM-2").focus();
  await turn(h, true);
  assert.ok(article(h.doc, "ACM-2").hasAttribute("data-qa-open-card"));
  assert.equal(h.replaced[h.replaced.length - 1], "/?tab=p-p1&card=ACM-2");
  h.doc.dispatchEvent({ type: "keydown", key: "Escape", target: h.doc.body });
  assert.equal(h.replaced[h.replaced.length - 1], "/?tab=p-p1");
});

test("(c) narrowed with the focus in a box, the box is scrolled into view", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-2").querySelector("a[data-qa-card-open]"));
  const box = h.doc.getElementById("note-t-ACM-2");
  box.value = "typed";
  box.focus();
  const scrolled = [];
  box.scrollIntoView = (how) => scrolled.push(how);
  await turn(h, false);
  assert.equal(h.doc.activeElement, box);
  assert.equal(scrolled.length, 1);
});

// (i) the ruling of 2026-12-10: a click on the board outside the open panel closes it, as Esc does.
const pointer = (doc, down, up) => {
  down.dispatchEvent({ type: "pointerdown", target: down, button: 0 });
  return click(doc, up || down);
};

test("(i) a click on the board outside the panel closes it, the focus back on its card, the text kept", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  h.doc.getElementById("note-t-ACM-1").value = "kept as Esc keeps it";
  pointer(h.doc, boardOf(h.doc).querySelector(".qa-lanes-under"));
  await settle();
  assert.equal(h.doc.querySelectorAll("article[data-qa-open-card]").length, 0);
  assert.equal(h.doc.activeElement, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  assert.equal(h.doc.getElementById("note-t-ACM-1").value, "kept as Esc keeps it");
  assert.equal(h.replaced[h.replaced.length - 1], "/?tab=p-p1");
  assert.deepEqual(h.fetched, []);
});

test("(i) a click on another card's opener moves the panel there; on another card's press, the panel closes and the press goes", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  const opener = card(h.doc, "ACM-2").querySelector("a.qa-card-id");
  assert.ok(pointer(h.doc, opener).defaultPrevented);
  assert.ok(article(h.doc, "ACM-2").hasAttribute("data-qa-open-card"));
  assert.ok(!article(h.doc, "ACM-1").hasAttribute("data-qa-open-card"));
  // ACM-1 open again; its neighbour's Accept is pressed in one click
  click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  const event = pointer(h.doc, acceptOf(h.doc, "ACM-2"));
  assert.ok(!event.defaultPrevented);                             // the browser's submit goes on: the press is made
  assert.equal(h.doc.querySelectorAll("article[data-qa-open-card]").length, 0);
});

test("(i) a click inside the panel, or one that started there, does not close it; nor a click off the board", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  const panel = article(h.doc, "ACM-1");
  pointer(h.doc, panel.querySelector("h3"));
  pointer(h.doc, panel.querySelector("h3"), boardOf(h.doc).querySelector(".qa-lanes-under"));
  pointer(h.doc, h.doc.querySelector("h1"));
  await settle();
  assert.ok(panel.hasAttribute("data-qa-open-card"));
});

test("(i) narrow: a click on the page closes nothing and changes no address", async () => {
  const h = harness({ wide: false });
  pointer(h.doc, h.doc.querySelector("h1"));
  pointer(h.doc, boardOf(h.doc).querySelector(".qa-lanes-under"));
  assert.deepEqual(h.replaced, []);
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

test("fix-1 (i) with W-J9: while a press from the panel is on its way, a click on another card moves the panel; that ticket's button stays off", async () => {
  const h = harness();
  let answer;
  h.win.fetch = (url, init) => (init && init.method === "POST" ? new Promise((resolve, reject) => { answer = reject; })
    : Promise.resolve({ ok: true, status: 200, text: () => Promise.resolve("") }));
  click(h.doc, card(h.doc, "ACM-2").querySelector("a[data-qa-card-open]"));
  const onCard = card(h.doc, "ACM-2").querySelector("button[data-qa-card-press]");
  const form = h.doc.getElementById("qa-form-t-ACM-2");
  const button = form.querySelectorAll("button").filter((one) => one.getAttribute("value") === "accept")[0];
  h.doc.dispatchEvent({ type: "submit", target: form, submitter: button });
  await settle();
  const opener = card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]");
  assert.ok(pointer(h.doc, opener).defaultPrevented);
  assert.ok(article(h.doc, "ACM-1").hasAttribute("data-qa-open-card"));
  assert.ok(!article(h.doc, "ACM-2").hasAttribute("data-qa-open-card"));
  assert.ok(onCard.disabled, "the ticket on its way still offers no second press");
  answer(new Error("network"));
  await settle();
  assert.ok(!onCard.disabled);
});

// --- Ruled 2026-12-10 (the refactor pass): the pending watch draws a pressed section again without its result sentence (said once);
// the focus that was in that section goes to the section's heading, never to the page. Stacked and lanes alike, `lanes` off included. ---

const ANSWER = FIX("lanes_answer_accept.html");
// What /section answers a few seconds later: the same block, the sentence said once gone, where it is now read.
const LATER = ANSWER.replace(/\s*<p class="qa-result"[\s\S]*?<\/p>/, "").replace(/<p class="qa-card-said"[\s\S]*?<\/p>/, "")
  .replace(' data-qa-pending="1"', "").replace("Where it is now is being read.", "It is with the Lead.");
const watchAsk = async (h) => { h.timers.filter((one) => !one.cleared && !one.ran && one.ms === 4000).forEach((one) => { one.ran = true; one.fn(); }); await settle(); };
const pressInSection = async (h, id) => {
  const button = h.doc.getElementById("acts-t-" + id).querySelectorAll("button").filter((one) => one.getAttribute("value") === "accept")[0];
  h.doc.dispatchEvent({ type: "submit", target: button.closest("form"), submitter: button });
  await settle();
};
const titleOf = (doc, id) => doc.getElementById("acts-t-" + id).closest("article").querySelector("h3");

for (const [name, options, answer, later] of [
  ["lanes on, the stacked list (narrow)", { wide: false }, ANSWER, LATER],
  ["lanes on, the open card's panel", { open: "ACM-2" }, ANSWER, LATER],
]) {
  test("the pending watch redraws a pressed section with no result sentence: the focus goes to its heading (" + name + ")", async () => {
    const h = harness(options);
    h.answers.post = () => ({ status: 200, body: answer });
    h.answers.other = () => ({ status: 200, body: later });
    if (options.open) click(h.doc, card(h.doc, options.open).querySelector("a[data-qa-card-open]"));
    await pressInSection(h, "ACM-2");
    assert.ok(h.doc.activeElement.matches(".qa-result"));                  // the press's answer: on its sentence
    await watchAsk(h);
    assert.ok(h.fetched.some(([url]) => url.startsWith("/section?key=t-ACM-2")));
    assert.equal(h.doc.getElementById("acts-t-ACM-2").querySelector(".qa-result"), null);
    assert.match(h.doc.getElementById("acts-t-ACM-2").textContent, /It is with the Lead/);
    assert.equal(h.doc.activeElement, titleOf(h.doc, "ACM-2"));
    assert.equal(titleOf(h.doc, "ACM-2").getAttribute("tabindex"), "-1");
  });

  test("the pending watch's redraw moves no focus that was not in the section (" + name + ")", async () => {
    for (const where of ["elsewhere", "page"]) {
      const h = harness(options);
      h.answers.post = () => ({ status: 200, body: answer });
      h.answers.other = () => ({ status: 200, body: later });
      if (options.open) click(h.doc, card(h.doc, options.open).querySelector("a[data-qa-card-open]"));
      await pressInSection(h, "ACM-2");
      const other = h.doc.querySelector("a[data-qa-tab]");
      if (where === "elsewhere") other.focus(); else h.doc.activeElement.blur();
      await settle();
      const before = h.doc.activeElement;
      await watchAsk(h);
      assert.equal(h.doc.getElementById("acts-t-ACM-2").querySelector(".qa-result"), null, where);
      assert.equal(h.doc.activeElement, before, where);
      assert.equal(titleOf(h.doc, "ACM-2").getAttribute("tabindex"), null, where);
    }
  });
}

test("a press from a card: the watch's redraw keeps the focus in the card's part, and a part redrawn under no focus moves nothing", async () => {
  for (const where of ["card", "elsewhere"]) {
    const h = harness();
    h.answers.other = () => ({ status: 200, body: LATER });
    const button = acceptOf(h.doc, "ACM-2");
    h.doc.dispatchEvent({ type: "submit", target: h.doc.getElementById(button.getAttribute("form")), submitter: button });
    await settle();
    assert.ok(card(h.doc, "ACM-2").contains(h.doc.activeElement));
    const other = card(h.doc, "ACM-1").querySelector("a");
    if (where === "elsewhere") other.focus();
    await settle();
    await watchAsk(h);
    assert.match(h.doc.getElementById("acts-t-ACM-2").textContent, /It is with the Lead/);
    if (where === "card") assert.ok(card(h.doc, "ACM-2").querySelector("[data-qa-card-act]").contains(h.doc.activeElement));
    else assert.equal(h.doc.activeElement, other);
    assert.equal(titleOf(h.doc, "ACM-2").getAttribute("tabindex"), null);
  }
});

test("the focus resting on a section's heading does not hold the section back, and stays on the heading when it is drawn again", async () => {
  const h = harness({ wide: false });
  h.answers.other = () => ({ status: 200, body: LATER });
  h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_lane.html") });       // ACM-2 is back in round 1: its section changes
  await pressInSection(h, "ACM-2");
  await watchAsk(h);
  assert.equal(h.doc.activeElement, titleOf(h.doc, "ACM-2"));
  await poll(h);
  const unit = titleOf(h.doc, "ACM-2").closest("article");
  assert.ok(!unit.hasAttribute("data-qa-newer"));
  assert.match(unit.textContent, /QA complete/);                           // drawn again: round 1's button
  assert.equal(h.doc.activeElement, titleOf(h.doc, "ACM-2"));
});

test("a card's part drawn again with no sentence (a held press given back) under the focus resting in it: the focus is on its button", () => {
  const h = harness();
  const part = card(h.doc, "ACM-2").querySelector("[data-qa-card-act]");
  const held = h.doc.createElement("p");
  held.className = "qa-card-held";
  held.setAttribute("tabindex", "-1");
  held.textContent = "Accept sent 2027-01-15 08:03 UTC, settling.";
  part.querySelector("button").replaceWith(held);
  held.focus();
  api.cardActs(h.doc, h.doc.getElementById("acts-t-ACM-2"), null);           // the block as the page has it: the button is back
  const now = card(h.doc, "ACM-2").querySelector("[data-qa-card-act]");
  assert.equal(now.querySelector(".qa-card-held"), null);
  assert.equal(h.doc.activeElement, now.querySelector("button[data-qa-card-press]"));
});

test("a held press given back while he is on another control of the card: the card's settling chip goes with its part, not at the board's next draw", () => {
  const h = harness();
  const mine = card(h.doc, "ACM-2");
  const part = mine.querySelector("[data-qa-card-act]");
  const held = h.doc.createElement("p");
  held.className = "qa-card-held";
  held.textContent = "Accept sent 2027-01-15 08:03 UTC, settling.";
  part.querySelector("button").replaceWith(held);
  const chip = h.doc.createElement("span");                       // as the service draws a held card's chip
  chip.className = "qa-chip";
  chip.setAttribute("data-qa-chip-settling", "");
  chip.textContent = "Not counted";
  mine.querySelector(".qa-card-top").appendChild(chip);
  const other = card(h.doc, "ACM-1").querySelector(".qa-card-top").appendChild(h.doc.importNode(chip, true));     // another card's, still settling
  mine.querySelector("a.qa-card-id").focus();                     // his own focus on the card: the board is held, its part is not
  api.cardActs(h.doc, h.doc.getElementById("acts-t-ACM-2"), null);           // the block as the page has it: the button is back
  assert.ok(mine.querySelector("button[data-qa-card-press]"));
  assert.equal(mine.querySelectorAll("[data-qa-chip-settling]").length, 0);
  assert.ok(!/Not counted/.test(mine.textContent));
  assert.ok(other.isConnected);
  assert.equal(h.doc.activeElement, mine.querySelector("a.qa-card-id"));
});

// --- what the refactor pass's mutation run found no test for ---

const zero = async (h) => { h.timers.filter((one) => one.ms === 0 && !one.cleared && !one.ran).forEach((one) => { one.ran = true; one.fn(); }); await settle(); };

test("only Esc closes the panel: a key typed in its notes box does not", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  const box = h.doc.getElementById("note-t-ACM-1");
  box.focus();
  for (const key of ["a", "Enter", "Tab", " "]) h.doc.dispatchEvent({ type: "keydown", key, target: box });
  assert.ok(article(h.doc, "ACM-1").hasAttribute("data-qa-open-card"));
  assert.equal(h.doc.activeElement, box);
});

test("a click with a modifier on a card's link is the browser's (a new tab), and opens nothing here", async () => {
  const h = harness();
  const opener = card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]");
  for (const modifier of ["metaKey", "ctrlKey", "shiftKey", "altKey"]) {
    const event = { type: "click", target: opener, button: 0, [modifier]: true };
    opener.dispatchEvent(event);
    assert.ok(!event.defaultPrevented, modifier);
  }
  const middle = { type: "click", target: opener, button: 1 };
  opener.dispatchEvent(middle);
  assert.ok(!middle.defaultPrevented);
  assert.equal(h.doc.querySelectorAll("article[data-qa-open-card]").length, 0);
});

test("click outside: the pointer came up in the panel, or the click was made by the keyboard: the panel stays", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  const panel = article(h.doc, "ACM-1");
  const under = boardOf(h.doc).querySelector(".qa-lanes-under");
  pointer(h.doc, under, panel.querySelector("h3"));                  // down on the board, up in the panel
  assert.ok(panel.hasAttribute("data-qa-open-card"));
  // down on the board with no click (a drag that left the window), then Enter on a card's button: a click the keyboard made
  under.dispatchEvent({ type: "pointerdown", target: under, button: 0 });
  h.doc.dispatchEvent({ type: "keydown", key: "Enter", target: acceptOf(h.doc, "ACM-2") });
  click(h.doc, acceptOf(h.doc, "ACM-2"));
  assert.ok(panel.hasAttribute("data-qa-open-card"));
  // a real click outside, then a keyboard's click: the first closes it; opened again, the second does not
  pointer(h.doc, under);
  assert.ok(!panel.hasAttribute("data-qa-open-card"));
  click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  click(h.doc, under);
  assert.ok(panel.hasAttribute("data-qa-open-card"));
});

test("click outside on another card's press: the focus is not taken back to the card the panel was opened from", async () => {
  const h = harness();
  const from = card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]");
  click(h.doc, from);
  const accept = acceptOf(h.doc, "ACM-2");
  accept.focus();                                                     // the click's own focus
  pointer(h.doc, accept);
  assert.equal(h.doc.querySelectorAll("article[data-qa-open-card]").length, 0);
  assert.equal(h.doc.activeElement, accept);
});

test("New ticket on the board's head shows the Planning tab's New Ticket box, in the address, with the focus in it", async () => {
  const h = harness();
  const link = boardOf(h.doc).querySelector("a[data-qa-goto-new]");
  const event = click(h.doc, link);
  assert.ok(event.defaultPrevented);
  assert.ok(!h.doc.querySelector('[data-qa-panel="planning"]').hasAttribute("hidden"));
  assert.equal(h.replaced[h.replaced.length - 1], link.getAttribute("href"));
  assert.equal(h.doc.activeElement, h.doc.getElementById("note-new"));
  assert.deepEqual(h.fetched, []);
});

test("a draft kept for a ticket (its block drawn again, the board's print the same): its card no longer presses, it opens", async () => {
  const h = harness();
  h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_draft.html") });
  assert.ok(acceptOf(h.doc, "ACM-2"));
  await poll(h);
  assert.equal(acceptOf(h.doc, "ACM-2"), null);                        // or the draft would go with a press he made without seeing it
  assert.equal(card(h.doc, "ACM-2").querySelector("[data-qa-card-act] a").textContent, "Open to accept");
});

test("a card's part that changed while the focus was on its button is drawn when he leaves it", async () => {
  const h = harness();
  h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_draft.html") });
  const accept = acceptOf(h.doc, "ACM-2");
  accept.focus();
  await poll(h);
  assert.equal(h.doc.activeElement, accept);                           // not drawn under him
  assert.ok(accept.isConnected);
  h.doc.querySelector("a[data-qa-tab]").focus();
  await zero(h);
  assert.equal(acceptOf(h.doc, "ACM-2"), null);
  assert.equal(card(h.doc, "ACM-2").querySelector("[data-qa-card-act] a").textContent, "Open to accept");
});

test("the section's watch draws the card's part from what the service now says", async () => {
  const h = harness();
  h.answers.other = () => ({ status: 200, body: LATER.replace("Accept, pressed by alice", "Accept landed, pressed by alice") });
  const button = acceptOf(h.doc, "ACM-2");
  h.doc.dispatchEvent({ type: "submit", target: h.doc.getElementById(button.getAttribute("form")), submitter: button });
  await settle();
  card(h.doc, "ACM-1").querySelector("a").focus();
  await watchAsk(h);
  assert.match(card(h.doc, "ACM-2").querySelector("[data-qa-card-act]").textContent, /Accept landed, pressed by alice/);
});

test("a board held back is not drawn while the focus is on the foot bar's button, and Show the newer state puts it on the same card", async () => {
  const h = harness();
  h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_lane.html") });      // ACM-2 changes lane; ACM-1 stays
  const mine = card(h.doc, "ACM-1").querySelector("a");
  mine.focus();
  await poll(h);
  assert.ok(boardOf(h.doc).hasAttribute("data-qa-newer"));
  const button = showNewer(h.doc);
  button.focus();
  await zero(h);                                                       // the release his leaving the board asks for
  assert.ok(boardOf(h.doc).hasAttribute("data-qa-newer"));           // not yet: the button would go from under him
  assert.equal(h.doc.activeElement, button);
  click(h.doc, button);
  await settle();
  assert.ok(!boardOf(h.doc).hasAttribute("data-qa-newer"));
  assert.equal(h.doc.activeElement, card(h.doc, "ACM-1").querySelector("a"));
});

test("a section held back while its card was open is drawn when the card is closed, or another is opened", async () => {
  for (const how of ["close", "move"]) {
    const h = harness();
    h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_lane.html") });    // ACM-2 is back in round 1
    click(h.doc, card(h.doc, "ACM-2").querySelector("a[data-qa-card-open]"));
    h.doc.activeElement.blur();
    await poll(h);
    assert.match(article(h.doc, "ACM-2").textContent, /Accept/, how);
    assert.ok(article(h.doc, "ACM-2").hasAttribute("data-qa-newer"), how);
    if (how === "close") h.doc.dispatchEvent({ type: "keydown", key: "Escape", target: h.doc.body });
    else click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
    await settle();
    assert.ok(!article(h.doc, "ACM-2").hasAttribute("data-qa-newer"), how);
    assert.match(article(h.doc, "ACM-2").textContent, /QA complete/, how);
  }
});

// --- QA of the refactor branch: a card's press on its way while something else draws the board (a board held back released when
// the pressed button, turned off, loses the focus; the poll's draw). The card's part is not drawn under the press and stays off, as
// a section with a press on its way is not drawn (W-J9). ---

function flying(h) {
  const plain = h.win.fetch;
  const post = {};
  h.win.fetch = (url, init) => (init && init.method === "POST"
    ? new Promise((resolve, reject) => { post.answer = (body) => resolve({ ok: true, status: 200, redirected: false, url, text: () => Promise.resolve(body) }); post.fail = () => reject(new Error("network")); })
    : plain(url, init));
  return post;
}
const pressCard = async (h, id) => {
  const button = acceptOf(h.doc, id);
  button.focus();
  h.doc.dispatchEvent({ type: "submit", target: h.doc.getElementById(button.getAttribute("form")), submitter: button });
  await settle();
  return button;
};
const onItsWay = (doc, id) => card(doc, id).querySelector("[data-qa-sending]");

test("a board held back is not released under a card's press on its way when the pressed button, turned off, loses the focus", async () => {
  const h = harness();
  const post = flying(h);
  h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_moved.html") });       // other cards moved: the board has a newer state
  card(h.doc, "ACM-1").querySelector("a").focus();
  await poll(h);
  assert.ok(boardOf(h.doc).hasAttribute("data-qa-newer"));
  const button = await pressCard(h, "ACM-2");
  assert.ok(button.disabled);
  assert.ok(onItsWay(h.doc, "ACM-2"));
  button.blur();                                                       // as the browser does to a focused button that is turned off
  await zero(h);
  await poll(h);                                                       // and the poll meanwhile
  assert.equal(acceptOf(h.doc, "ACM-2"), button, "the card's part is not drawn under the press");
  assert.ok(button.disabled);
  assert.ok(onItsWay(h.doc, "ACM-2"));
  assert.ok(card(h.doc, "ACM-43"), "the board is not drawn while a card's press is on its way");
  post.answer(FIX("lanes_answer_accept.html"));
  await settle();
  await zero(h);
  assert.match(card(h.doc, "ACM-2").querySelector("[data-qa-card-act]").textContent, /Accept, pressed by alice/);
  assert.equal(acceptOf(h.doc, "ACM-2"), null, "the copy kept from before the press is not drawn over what the press did");
  assert.ok(!boardOf(h.doc).hasAttribute("data-qa-newer"));
  h.doc.activeElement.blur();                                          // he leaves the card (the focus rested on what it says)
  await zero(h);
  await poll(h);                                                       // the next ask draws the board afresh
  assert.equal(card(h.doc, "ACM-43"), undefined);
  assert.ok(card(h.doc, "ACM-45"));
});

test("the poll's draw of the board during a card's press on its way leaves that card off, and the board is drawn after the answer", async () => {
  const h = harness();
  const post = flying(h);
  h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_moved.html") });
  const button = await pressCard(h, "ACM-2");
  button.blur();
  await zero(h);
  await poll(h);
  assert.equal(acceptOf(h.doc, "ACM-2"), button);
  assert.ok(button.disabled);
  assert.ok(onItsWay(h.doc, "ACM-2"));
  assert.ok(!boardOf(h.doc).hasAttribute("data-qa-newer"), "not said to be held back: it is the page's own press");
  assert.ok(h.doc.querySelectorAll("button[data-qa-card-press]").filter((one) => one !== button).every((one) => !one.disabled));
  post.answer(FIX("lanes_answer_accept.html"));
  await settle();
  await zero(h);
  assert.match(card(h.doc, "ACM-2").querySelector("[data-qa-card-act]").textContent, /Accept, pressed by alice/);
  assert.equal(acceptOf(h.doc, "ACM-2"), null);
  h.doc.activeElement.blur();
  await zero(h);
  await poll(h);
  assert.ok(card(h.doc, "ACM-45"));
});

test("a card's press that fails while the board has a newer state: the same button is back on, with the focus", async () => {
  const h = harness();
  const post = flying(h);
  h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_moved.html") });
  const button = await pressCard(h, "ACM-2");
  button.blur();
  await zero(h);
  await poll(h);
  post.fail();
  await settle();
  assert.equal(acceptOf(h.doc, "ACM-2"), button);
  assert.ok(!button.disabled);
  assert.equal(onItsWay(h.doc, "ACM-2"), null);
  assert.equal(h.doc.activeElement, button);
});

test("W-J16 (a): a card's press that fails is said on the card, where he pressed, not in its hidden section; narrow, in the section", async () => {
  for (const wide of [true, false]) {
    const h = harness({ wide });
    const post = flying(h);
    const button = await pressCard(h, "ACM-2");
    post.fail();
    await settle();
    const part = card(h.doc, "ACM-2").querySelector("[data-qa-card-act]");
    const onCard = part.querySelectorAll("[data-qa-failed]");
    const inSection = h.doc.getElementById("acts-t-ACM-2").querySelectorAll("[data-qa-failed]");
    assert.equal(onCard.length, wide ? 1 : 0, "wide " + wide);
    assert.equal(inSection.length, wide ? 0 : 1, "wide " + wide);
    const note = (wide ? onCard : inSection)[0];
    assert.match(note.textContent, /^No answer came back .*it is not known whether it was sent/);
    // A card has no box: only the section's note speaks of what he typed; the card's says the same first sentence and what to do.
    assert.equal(/What you typed is still in the box/.test(note.textContent), !wide, "wide " + wide);
    assert.match(note.textContent, /Nothing on this page was changed\. .*look at where things stand before you press again\.$/);
    assert.equal(note.getAttribute("role"), "alert");
    assert.ok(!button.disabled);
    assert.equal(h.doc.activeElement, button, "wide " + wide);           // the failure's rule, as today: the button back, with the focus
    // pressed again and failing again: one note, not two
    h.doc.dispatchEvent({ type: "submit", target: h.doc.getElementById(button.getAttribute("form")), submitter: button });
    await settle();
    post.fail();
    await settle();
    assert.equal(h.doc.querySelectorAll("[data-qa-failed]").length, 1, "wide " + wide);
  }
});

test("a press from the open panel on its way: a draw of the board leaves the card behind it off", async () => {
  const h = harness();
  const post = flying(h);
  h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_moved.html") });
  click(h.doc, card(h.doc, "ACM-2").querySelector("a[data-qa-card-open]"));
  const onCard = acceptOf(h.doc, "ACM-2");
  await pressInSection(h, "ACM-2");
  assert.ok(onCard.disabled);
  h.doc.activeElement.blur();
  await zero(h);
  await poll(h);
  assert.equal(acceptOf(h.doc, "ACM-2"), onCard);
  assert.ok(onCard.disabled);
  post.answer(FIX("lanes_answer_accept.html"));
  await settle();
  assert.match(card(h.doc, "ACM-2").querySelector("[data-qa-card-act]").textContent, /Accept, pressed by alice/);
});

// --- W-J13: the focus the page put on a card's answer after a press rests there, as on a section's heading: the board is drawn under
// it (another hand's change, the pressed ticket's own move) and the focus is put back on that ticket's card in its new place, or on the
// board's head if it left. Focus he moved himself onto a card's control still holds the board. ---

const answered = async (h, board) => {
  const post = flying(h);
  h.answers.board = () => ({ status: 200, body: FIX(board) });
  const button = await pressCard(h, "ACM-2");
  button.blur();                                                       // as the browser does to a focused button that is turned off
  await zero(h);
  await poll(h);                                                       // another hand's change, seen while the press is on its way
  assert.ok(card(h.doc, "ACM-43"), "not drawn under the press");
  post.answer(FIX("lanes_answer_accept.html"));
  await settle();
  await zero(h);
  const sentence = card(h.doc, "ACM-2").querySelector(".qa-card-said");
  assert.equal(h.doc.activeElement, sentence, "the page put the focus on the card's answer");
};

test("W-J13 (d): after a card's press is answered, another hand's change is drawn at the next ask, the focus back on the card's answer", async () => {
  const h = harness();
  await answered(h, "lanes_fragment_moved.html");
  await poll(h);                                                       // he touches nothing
  assert.equal(card(h.doc, "ACM-43"), undefined, "the other ticket's move is drawn");
  assert.ok(card(h.doc, "ACM-45"));
  assert.ok(!boardOf(h.doc).hasAttribute("data-qa-newer"), "not held back");
  const now = card(h.doc, "ACM-2").querySelector(".qa-card-said");
  assert.ok(now, "the card still says what the press did");
  assert.equal(h.doc.activeElement, now);
  assert.match(said(h.doc), /arrived/);                                // told once, as any change
  await poll(h);
  assert.equal(h.doc.activeElement, card(h.doc, "ACM-2").querySelector(".qa-card-said"), "still resting there");
});

test("W-J13 (e): the pressed ticket itself moved during the press: the card ends in the lane the board has, the focus on it", async () => {
  const h = harness();
  await answered(h, "lanes_fragment_lane.html");
  await poll(h);
  const lanes = boardOf(h.doc).querySelectorAll("section.qa-lane");
  const at = lanes.findIndex((lane) => lane.querySelectorAll("li[data-qa-card]").some((one) => one.getAttribute("data-qa-card") === "t-ACM-2"));
  assert.equal(at, 3, "in the QA lane, as the board has it");
  assert.match(card(h.doc, "ACM-2").querySelector("[data-qa-card-act]").textContent, /Open to try/);
  assert.ok(card(h.doc, "ACM-2").contains(h.doc.activeElement), "the focus is on the ticket's card in its new place");
  assert.ok(!boardOf(h.doc).hasAttribute("data-qa-newer"));
});

test("W-J13: the pressed ticket left the board during the press: the focus goes to the board's head, never to the page", async () => {
  const h = harness();
  await answered(h, "lanes_fragment_gone.html");
  await poll(h);
  assert.equal(card(h.doc, "ACM-2"), undefined);
  assert.equal(h.doc.activeElement, boardOf(h.doc).querySelector(".qa-board-count"));
  h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_moved.html") });     // another change while it rests on the head
  await poll(h);
  assert.ok(card(h.doc, "ACM-45"), "drawn under the head");
  assert.equal(h.doc.activeElement, boardOf(h.doc).querySelector(".qa-board-count"), "still on the head, never the page");
});

test("W-J13: after the answer, focus he moves himself onto a card's control holds the board, with the foot bar", async () => {
  const h = harness();
  await answered(h, "lanes_fragment_moved.html");
  card(h.doc, "ACM-1").querySelector("a").focus();
  await zero(h);
  await poll(h);
  assert.ok(card(h.doc, "ACM-43"), "held while he is on a card");
  assert.ok(boardOf(h.doc).hasAttribute("data-qa-newer"));
  assert.ok(h.doc.querySelector("[data-qa-lines] button"), "the foot bar offers the newer state");
});

// A ticket that went to a lane where its card has no part of its own (nothing of it waits for him): the fragment's card without it.
const NO_PART = (name) => FIX(name).replace(/(<li[^>]*data-qa-card="t-ACM-2"[\s\S]*?)<div class="qa-card-act" data-qa-card-act="t-ACM-2">[\s\S]*?<\/div>/, "$1");

test("W-J13: the pressed ticket's card has no part in its new lane: the focus the page puts on its link rests, and the board is drawn under it", async () => {
  const h = harness();
  await answered(h, "lanes_fragment_moved.html");
  h.answers.board = () => ({ status: 200, body: NO_PART("lanes_fragment_lane.html") });
  await poll(h);
  const link = () => card(h.doc, "ACM-2").querySelector("a");
  assert.equal(card(h.doc, "ACM-2").querySelector("[data-qa-card-act]"), null);
  assert.equal(h.doc.activeElement, link(), "on the card's link, never the page");
  h.answers.board = () => ({ status: 200, body: NO_PART("lanes_fragment_moved.html") });     // another hand's change
  await poll(h);
  assert.ok(card(h.doc, "ACM-45"), "drawn under the resting focus");
  assert.ok(!boardOf(h.doc).hasAttribute("data-qa-newer"), "not held back");
  assert.equal(h.doc.activeElement, link(), "back on the card's link");
});

test("W-J13: a link the page rested the focus on, left and come back to by him, is his: the board is held", async () => {
  const h = harness();
  await answered(h, "lanes_fragment_moved.html");
  h.answers.board = () => ({ status: 200, body: NO_PART("lanes_fragment_lane.html") });
  await poll(h);
  const link = card(h.doc, "ACM-2").querySelector("a");
  assert.equal(h.doc.activeElement, link);
  card(h.doc, "ACM-1").querySelector("a").focus();                     // he tabs away
  link.focus();                                                        // and back
  await zero(h);
  h.answers.board = () => ({ status: 200, body: NO_PART("lanes_fragment_moved.html") });
  await poll(h);
  assert.equal(card(h.doc, "ACM-45"), undefined, "not drawn under him");
  assert.ok(boardOf(h.doc).hasAttribute("data-qa-newer"));
  assert.equal(h.doc.activeElement, link, "the same link, untouched");
});

test("W-J13: the answer to a card's press on a ticket that left rests too: the board is drawn under it, the focus on the board's head", async () => {
  const h = harness();
  h.answers.post = () => ({ status: 200, body: FIX("lanes_answer_gone.html") });
  h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_gone.html") });
  await pressCard(h, "ACM-2");
  await zero(h);
  assert.match(h.doc.activeElement.textContent, /That ticket is not in the list/);
  await poll(h);
  assert.equal(card(h.doc, "ACM-2"), undefined, "drawn: the ticket is gone from the board");
  assert.ok(!boardOf(h.doc).hasAttribute("data-qa-newer"), "not held back");
  assert.equal(h.doc.activeElement, boardOf(h.doc).querySelector(".qa-board-count"));
});

test("W-J6: a page narrowed to a phase asks the poll, the fragment and a block for the same phase; its links keep it", async () => {
  const h = harness({ html: FIX("lanes_phase_page.html") });
  h.answers.board = () => ({ status: 200, body: FIX("lanes_phase_fragment.html") });
  const poll = h.timers.filter((one) => !one.cleared).sort((a, b) => a.ms - b.ms).pop();
  poll.fn();
  await settle();
  const urls = h.fetched.map(([url]) => url);
  assert.ok(urls.includes("/view/version?phase=goal-2"), JSON.stringify(urls));
  assert.ok(urls.includes("/view/board?tab=p-p1&phase=goal-2"), JSON.stringify(urls));
  assert.equal(card(h.doc, "ACM-41"), undefined);                          // outside the phase: drawn by neither
  assert.ok(card(h.doc, "ACM-43"));
  const tab = h.doc.querySelectorAll("a[data-qa-tab]").filter((one) => one.getAttribute("data-qa-tab") === "planning")[0];
  click(h.doc, tab);
  await settle();
  assert.deepEqual(h.replaced.slice(-1), ["/?tab=planning&phase=goal-2"]);
});

test("W-J21: narrowed, the tab on view whose tickets have all left the phase stays, counting 0; the page stays on it", async () => {
  const h = harness({ html: FIX("lanes_phase_page.html") });
  h.answers.board = () => ({ status: 200, body: FIX("lanes_phase_fragment_no_app.html") });
  const poll = h.timers.filter((one) => !one.cleared).sort((a, b) => a.ms - b.ms).pop();
  poll.fn();
  await settle();
  assert.deepEqual(h.replaced, []);
  const app = h.doc.querySelectorAll("a[data-qa-tab]").filter((one) => one.getAttribute("data-qa-tab") === "p-p1")[0];
  assert.equal(app.getAttribute("aria-current"), "page");
  assert.match(app.textContent, /App 0/);
  assert.equal(said(h.doc), "2 tickets left.");
});

test("W-J6: a goal id as the board may send it is one encoded value in the page's own asks", async () => {
  const h = harness({ html: FIX("lanes_phase_page.html").replace('data-qa-phase="goal-2"', 'data-qa-phase="g&amp;card=ACM-1#x y"') });
  h.answers.board = () => ({ status: 200, body: FIX("lanes_phase_fragment.html") });
  const poll = h.timers.filter((one) => !one.cleared).sort((a, b) => a.ms - b.ms).pop();
  poll.fn();
  await settle();
  const urls = h.fetched.map(([url]) => url);
  assert.ok(urls.includes("/view/version?phase=g%26card%3DACM-1%23x%20y"), JSON.stringify(urls));
  assert.ok(urls.includes("/view/board?tab=p-p1&phase=g%26card%3DACM-1%23x%20y"), JSON.stringify(urls));
});

test("W-J6: a page drawn with no phase asks as before", async () => {
  const h = harness();
  const poll = h.timers.filter((one) => !one.cleared).sort((a, b) => a.ms - b.ms).pop();
  poll.fn();
  await settle();
  assert.ok(h.fetched.every(([url]) => !url.includes("phase")), JSON.stringify(h.fetched));
});

// --- W-J19: the seventh lane, Complete: its cards are no cards the page counts, presses or opens ---

test("W-J19: a ticket arriving in Complete redraws the board and says nothing; its cards are none the page counts", async () => {
  const h = harness();
  h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_closed.html") });       // only the closed list moved: ACM-301 closed
  await poll(h);
  const lane = boardOf(h.doc).querySelector("section.qa-lane-complete");
  assert.ok(lane.querySelectorAll("li[data-qa-closed]").some((one) => one.getAttribute("data-qa-closed") === "a-ACM-301"));
  assert.equal(lane.querySelectorAll("li[data-qa-card]").length, 0);
  assert.equal(said(h.doc), "");
});

test("W-J19: a Complete card's link is the browser's: nothing opens over anything", async () => {
  const h = harness();
  h.answers.board = () => ({ status: 200, body: FIX("lanes_fragment_closed.html") });
  await poll(h);
  const link = boardOf(h.doc).querySelector("li[data-qa-closed] a");
  const event = click(h.doc, link);
  assert.ok(!event.defaultPrevented);
  assert.equal(h.doc.querySelectorAll("article[data-qa-open-card]").length, 0);
});
