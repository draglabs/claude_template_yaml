/* W-H7: the open view keeps itself current. The real view.js, run against the service's own pages and fragments (tests/js/fixtures,
   drawn by the service: test_self_refresh_fixtures.py checks they still are) in a stand-in document (mini_dom.js). */
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const dom = require("./mini_dom.js");
const api = require("../../qa/static/view.js");

const FIX = (name) => fs.readFileSync(path.join(__dirname, "fixtures", name), "utf8");
const settle = async () => { for (let i = 0; i < 20; i += 1) await new Promise((resolve) => setImmediate(resolve)); };

function harness(options = {}) {
  const html = options.html || FIX("page.html");
  const doc = dom.page(html);
  const timers = [];
  const fetched = [];
  const replaced = [];
  const scrolled = [];
  const listeners = {};
  const answers = {
    version: options.version || (() => ({ status: 200, body: JSON.stringify({ version: current(doc).version, ages: Number(current(doc).ages), heard: "Heard from the board less than a minute ago.", board_ok: true, signed_in: true }) })),
    board: options.board || (() => ({ status: 200, body: FIX("fragment_same.html") })),
  };
  const win = {
    document: doc, location: { search: options.search || "?tab=p-p1" }, history: { replaceState: (s, t, url) => replaced.push(url) },
    DOMParser: dom.DOMParser, FormData: class {}, URLSearchParams,
    setTimeout: (fn, ms) => { const one = { fn, ms, cleared: false, ran: false }; timers.push(one); return one; },
    clearTimeout: (one) => { if (one) one.cleared = true; },
    scrollBy: (x, y) => scrolled.push(y),
    addEventListener: (type, fn) => { (listeners[type] = listeners[type] || []).push(fn); },
    fetch: (url, init) => {
      fetched.push(url);
      const which = url.startsWith("/view/version") ? "version" : url.startsWith("/view/board") ? "board" : "other";
      if (which === "other") return Promise.resolve({ ok: true, status: 200, text: () => Promise.resolve("") });
      let answer;
      try { answer = answers[which](url, init); } catch (e) { return Promise.reject(e); }
      if (answer === "throw") return Promise.reject(new Error("network"));
      return Promise.resolve({ ok: answer.status >= 200 && answer.status < 300, status: answer.status,
                               json: () => Promise.resolve(JSON.parse(answer.body)), text: () => Promise.resolve(answer.body) });
    },
  };
  win.parent = win;
  const live = () => timers.filter((one) => !one.cleared && !one.ran);
  const tick = async () => {
    const next = live()[0];
    assert.ok(next, "a timer is waiting");
    next.ran = true;
    next.fn();
    await settle();
    return next.ms;
  };
  return { doc, win, timers, fetched, replaced, scrolled, listeners, answers, live, tick };
}

function current(doc) {
  const el = doc.getElementById("qa-refresh");
  return { version: el.getAttribute("data-qa-version"), ages: el.getAttribute("data-qa-ages") };
}

function versionOf(name) { return /data-qa-version="([^"]+)"/.exec(FIX(name))[1]; }

// The page's poll answers that the version is that of `name`, and the fragment is `name`.
function changeTo(h, name, extra = {}) {
  h.answers.version = () => ({ status: 200, body: JSON.stringify(Object.assign({ version: versionOf(name), ages: 6000000, heard: "Heard from the board less than a minute ago.", board_ok: true, signed_in: true }, extra)) });
  h.answers.board = () => ({ status: 200, body: FIX(name) });
}

function start(h) { api.start(h.win, h.doc); return h; }
function said(doc) { return doc.querySelector("[data-qa-said]").textContent; }
function unit(doc, key) { return doc.querySelector('[data-qa-unit="' + key + '"]'); }
function units(doc, panel) { return doc.querySelector('[data-qa-panel="' + panel + '"]').querySelectorAll("[data-qa-unit]").map((one) => one.getAttribute("data-qa-unit")); }
function count(doc, tab) { return doc.querySelector('a[data-qa-tab="' + tab + '"] .qa-count').textContent.replace(/\D/g, ""); }
function type(doc, id, text) { const box = doc.getElementById(id); box.value = text; box.focus(); return box; }

test("off: a page without the refresh's element starts no timer and asks for nothing", async () => {
  const html = FIX("page.html").replace(/<!-- refresh -->[\s\S]*?<!-- \/refresh -->/, "");
  const h = start(harness({ html }));
  await settle();
  assert.equal(h.timers.length, 0);
  assert.deepEqual(h.fetched, []);
});

test("on: the page asks for the version after the period the service gave it, and with nothing changed asks for nothing else", async () => {
  const h = start(harness());
  assert.equal(h.live().length, 1);
  assert.equal(await h.tick(), 20000);
  assert.deepEqual(h.fetched, ["/view/version"]);
  assert.equal(h.live().length, 1);
  assert.equal(h.live()[0].ms, 20000);
  assert.equal(h.doc.querySelector("[data-qa-heard]").textContent, "Heard from the board less than a minute ago.");
  assert.equal(said(h.doc), "");
});

test("a changed version draws what changed in place: arrivals, a departure, a changed head, the counts and a new tab; focus, tab and page stay", async () => {
  const h = start(harness());
  const tabLink = h.doc.querySelector('a[data-qa-tab="p-p1"]');
  tabLink.focus();
  const acts2 = h.doc.getElementById("acts-t-ACM-2");
  const body = h.doc.body;
  changeTo(h, "fragment_changed.html");
  await h.tick();
  assert.deepEqual(h.fetched, ["/view/version", "/view/board?tab=p-p1"]);
  assert.equal(h.doc.body, body);                                            // no reload: the same document
  assert.deepEqual(units(h.doc, "p-p1"), ["t-ACM-2", "t-ACM-3"]);
  assert.deepEqual(units(h.doc, "p-p2"), ["t-ACM-4"]);
  assert.equal(h.doc.querySelector('[data-qa-panel="p-p2"]').hidden, true);
  assert.equal(h.doc.querySelector('[data-qa-panel="p-p1"]').hidden, false);
  assert.deepEqual(h.doc.querySelectorAll("a[data-qa-tab]").map((one) => one.getAttribute("data-qa-tab")), ["p-p1", "p-p2", "planning"]);
  assert.equal(count(h.doc, "p-p1"), "2");
  assert.equal(count(h.doc, "p-p2"), "1");
  assert.equal(h.doc.querySelector('a[aria-current="page"]').getAttribute("data-qa-tab"), "p-p1");
  assert.match(unit(h.doc, "t-ACM-2").textContent, /try two, again/);
  assert.equal(h.doc.getElementById("acts-t-ACM-2"), acts2);                // only its head changed: its notes block is the same element
  assert.equal(h.doc.activeElement, tabLink);
  assert.deepEqual(h.doc.lost, []);
  assert.equal(said(h.doc), "2 tickets arrived, 1 left and 1 changed.");
  assert.equal(current(h.doc).version, versionOf("fragment_changed.html"));
  assert.deepEqual(h.replaced, []);
});

test("the same section with a new stage is drawn again: the class, the head and the press button", async () => {
  const h = start(harness());
  changeTo(h, "fragment_back.html");
  await h.tick();
  const back = unit(h.doc, "t-ACM-1");
  assert.equal(back.getAttribute("class"), "qa-ticket qa-ticket-2");
  assert.match(back.querySelector("h3").textContent + back.textContent, /Final accept/);
  assert.ok(back.querySelectorAll("button").some((one) => one.textContent === "Accept"));
});

test("an announcement is made once: a poll that brings nothing new says nothing again", async () => {
  const h = start(harness());
  changeTo(h, "fragment_changed.html");
  await h.tick();
  const region = h.doc.querySelector("[data-qa-said]");
  let writes = 0;
  const real = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(Object.getPrototypeOf(region)), "textContent");
  Object.defineProperty(region, "textContent", { get() { return real.get.call(this); }, set(v) { writes += 1; real.set.call(this, v); } });
  await h.tick();
  await h.tick();
  assert.equal(writes, 0);
  assert.equal(h.doc.querySelectorAll("[aria-live]").length, 1);
});

// --- what he is doing is never touched ---

test("a section whose notes box holds text is not drawn again: it is marked, the text and focus stay, and it is drawn when he leaves it", async () => {
  const h = start(harness());
  const box = type(h.doc, "note-t-ACM-1", "half a thought");
  changeTo(h, "fragment_back.html");
  await h.tick();
  const held = unit(h.doc, "t-ACM-1");
  assert.equal(held.getAttribute("class"), "qa-ticket qa-ticket-1");
  assert.equal(h.doc.getElementById("note-t-ACM-1"), box);
  assert.equal(box.value, "half a thought");
  assert.equal(h.doc.activeElement, box);
  const note = held.querySelector(".qa-newer");
  assert.ok(note);
  assert.equal(note.querySelector("button").textContent, "Show the newer state");
  assert.equal(note.querySelector("button").getAttribute("type"), "button");
  assert.match(said(h.doc), /1 is held back while you are in it/);
  box.blur();                                                               // he leaves with text still in it: still held
  await h.tick();
  assert.equal(unit(h.doc, "t-ACM-1").getAttribute("class"), "qa-ticket qa-ticket-1");
  box.value = "";                                                           // he clears it and leaves
  box.focus();
  box.blur();
  for (const one of h.live().filter((t) => t.ms === 0)) { one.ran = true; one.fn(); }
  await settle();
  assert.equal(unit(h.doc, "t-ACM-1").getAttribute("class"), "qa-ticket qa-ticket-2");
  assert.equal(unit(h.doc, "t-ACM-1").querySelector(".qa-newer"), null);
});

test("Show the newer state draws it at once and keeps what he typed in the new box, with focus on it", async () => {
  const h = start(harness());
  type(h.doc, "note-t-ACM-1", "keep this");
  changeTo(h, "fragment_back.html");
  await h.tick();
  unit(h.doc, "t-ACM-1").querySelector(".qa-newer button").click();
  await settle();
  const fresh = unit(h.doc, "t-ACM-1");
  assert.equal(fresh.getAttribute("class"), "qa-ticket qa-ticket-2");
  const box = h.doc.getElementById("note-t-ACM-1");
  assert.equal(box.value, "keep this");
  assert.equal(h.doc.activeElement, box);
});

test("Show the newer state of a section that has no box any more shows what he typed, to copy", async () => {
  const h = start(harness());
  type(h.doc, "note-t-ACM-1", "words with nowhere to go");
  const pressed = FIX("fragment_back.html").replace(/(<div class="qa-acts" id="acts-t-ACM-1"[^>]*>)[\s\S]*?\n<\/div>/,
    '$1<p class="qa-pressed" role="status">Pressed.</p>\n</div>').replace(/(id="acts-t-ACM-1"[^>]*data-qa-fp=")[^"]+/, "$1zz.zz");
  h.answers.version = () => ({ status: 200, body: JSON.stringify({ version: "other", ages: 6000000, heard: "", board_ok: true, signed_in: true }) });
  h.answers.board = () => ({ status: 200, body: pressed });
  await h.tick();
  unit(h.doc, "t-ACM-1").querySelector(".qa-newer button").click();
  await settle();
  const kept = unit(h.doc, "t-ACM-1").querySelector(".qa-kept");
  assert.ok(kept);
  assert.match(kept.textContent, /words with nowhere to go/);
  assert.match(kept.textContent, /copy/i);
  assert.equal(h.doc.getElementById("note-t-ACM-1"), null);
});

test("a ticket that left while he was typing in it keeps its section, saying it is no longer waiting and that his text is still there", async () => {
  const h = start(harness());
  const box = type(h.doc, "note-t-ACM-1", "about the footer");
  changeTo(h, "fragment_changed.html");
  await h.tick();
  const kept = unit(h.doc, "t-ACM-1");
  assert.ok(kept);
  assert.equal(box.value, "about the footer");
  const words = kept.querySelector(".qa-newer").textContent;
  assert.match(words, /ACM-1 is no longer waiting for you/);
  assert.match(words, /still in the box/);
  assert.match(words, /Notes on tickets that are no longer waiting/);
  assert.match(said(h.doc), /1 left/);
  box.value = "";
  box.blur();
  for (const one of h.live().filter((t) => t.ms === 0)) { one.ran = true; one.fn(); }
  await settle();
  assert.equal(unit(h.doc, "t-ACM-1"), null);
});

test("the New Ticket box on the Planning tab, typed into and left for another tab, is not drawn again under him", async () => {
  const h = start(harness());
  api.showTab(h.doc, "planning");
  const box = type(h.doc, "note-new", "a new idea");
  api.showTab(h.doc, "p-p1");
  box.blur();
  const changed = FIX("fragment_same.html").replace(/(id="acts-new"[^>]*data-qa-fp=")[^"]+/, "$1changed.changed")
    .replace('A note for a new ticket (saved here; nothing is sent)', 'A note for a new ticket (saved here; nothing is sent) NEW WORDS');
  h.answers.version = () => ({ status: 200, body: JSON.stringify({ version: "moved", ages: 6000000, heard: "", board_ok: true, signed_in: true }) });
  h.answers.board = () => ({ status: 200, body: changed });
  await h.tick();
  assert.equal(h.doc.getElementById("note-new"), box);
  assert.equal(box.value, "a new idea");
  assert.ok(unit(h.doc, "new").querySelector(".qa-newer"));
});

test("a press or note in flight, an opener being read, or focus in an empty notes box each hold a section back", async () => {
  for (const how of ["flight", "opener", "focus", "link"]) {
    const h = start(harness());
    const held = unit(h.doc, "t-ACM-1");
    if (how === "flight") api.markInFlight(held.querySelector("form"));
    if (how === "opener") held.querySelector("details").open = true;
    if (how === "focus") h.doc.getElementById("note-t-ACM-1").focus();
    if (how === "link") held.querySelector("h3 a").focus();
    changeTo(h, "fragment_back.html");
    await h.tick();
    assert.equal(unit(h.doc, "t-ACM-1"), held, how);
    assert.equal(held.getAttribute("class"), "qa-ticket qa-ticket-1", how);
    assert.ok(held.querySelector(".qa-newer"), how);
    assert.deepEqual(h.doc.lost, [], how);
  }
});

test("busy keeps W-H4's rule by default (focus alone is not busy) and counts a focused notes box only when asked", () => {
  const h = harness();
  const acts = h.doc.getElementById("acts-t-ACM-1");
  h.doc.getElementById("note-t-ACM-1").focus();
  assert.equal(api.busy(acts), false);
  assert.equal(api.busy(acts, { focus: true }), true);
  h.doc.querySelector("h3 a").focus();
  assert.equal(api.busy(acts, { focus: true }), false);
});

test("the chat panel is outside every section: a refresh never touches it, its text or its focus", async () => {
  const h = start(harness());
  const chat = h.doc.createElement("div");
  chat.setAttribute("id", "qa-chat");
  const box = h.doc.createElement("textarea");
  box.setAttribute("id", "qa-chat-text");
  chat.appendChild(box);
  h.doc.body.appendChild(chat);
  type(h.doc, "qa-chat-text", "what is ACM-2 about?");
  changeTo(h, "fragment_changed.html");
  await h.tick();
  assert.equal(h.doc.getElementById("qa-chat-text"), box);
  assert.equal(box.value, "what is ACM-2 about?");
  assert.equal(h.doc.activeElement, box);
  assert.deepEqual(units(h.doc, "p-p1"), ["t-ACM-2", "t-ACM-3"]);
});

test("a held press's block is left to the held watch: the refresh never replaces it", async () => {
  const html = FIX("page.html").replace('<div class="qa-acts" id="acts-t-ACM-1" tabindex="-1"', '<div class="qa-acts" id="acts-t-ACM-1" tabindex="-1" data-qa-pending="held"');
  const h = start(harness({ html }));
  const acts = h.doc.getElementById("acts-t-ACM-1");
  changeTo(h, "fragment_back.html");
  await h.tick();
  assert.equal(h.doc.getElementById("acts-t-ACM-1"), acts);
});

test("a result sentence the page was showing is kept when the block it is in is drawn again", async () => {
  const h = start(harness());
  const acts = h.doc.getElementById("acts-t-ACM-1");
  const sentence = h.doc.createElement("p");
  sentence.className = "qa-result";
  sentence.textContent = "Saved. Nothing was sent.";
  acts.prepend(sentence);
  changeTo(h, "fragment_back.html");
  await h.tick();
  assert.match(h.doc.getElementById("acts-t-ACM-1").textContent, /Saved\. Nothing was sent\./);
});

// --- tabs ---

test("when the tab on view has gone it lands on the tab the service would open, says so, and puts it in the address", async () => {
  const h = start(harness());
  changeTo(h, "fragment_no_app.html");
  await h.tick();
  assert.deepEqual(h.doc.querySelectorAll("a[data-qa-tab]").map((one) => one.getAttribute("data-qa-tab")), ["p-p2", "planning"]);
  assert.equal(h.doc.querySelector('[data-qa-panel="p-p1"]'), null);
  assert.equal(h.doc.querySelector('a[aria-current="page"]').getAttribute("data-qa-tab"), "planning");
  assert.equal(h.doc.querySelector('[data-qa-panel="planning"]').hidden, false);
  assert.deepEqual(h.replaced, ["/?tab=planning"]);
  assert.match(said(h.doc), /App has no ticket waiting now, so this is Planning/);
});

test("a tab whose last ticket left while he was typing in it stays, with its section, until he is done", async () => {
  const h = start(harness());
  type(h.doc, "note-t-ACM-2", "still writing");
  changeTo(h, "fragment_no_app.html");
  await h.tick();
  assert.ok(h.doc.querySelector('[data-qa-panel="p-p1"]'));
  assert.equal(h.doc.querySelector('a[aria-current="page"]').getAttribute("data-qa-tab"), "p-p1");
  assert.equal(h.doc.getElementById("note-t-ACM-2").value, "still writing");
  assert.deepEqual(h.replaced, []);
});

// --- when to ask, and what it says ---

test("a hidden page asks nothing; coming back asks at once", async () => {
  const h = start(harness());
  h.doc.visibilityState = "hidden";
  h.doc.dispatchEvent({ type: "visibilitychange" });
  assert.equal(h.live().length, 0);
  h.doc.visibilityState = "visible";
  h.doc.dispatchEvent({ type: "visibilitychange" });
  await settle();
  assert.deepEqual(h.fetched, ["/view/version"]);
  assert.equal(h.live().length, 1);
});

test("the bubble's close stops the asking in a framed page", async () => {
  const html = FIX("page.html").replace("<body data-qa-origins", '<body class="qa-framed" data-qa-framed="1" data-qa-origins');
  const h = harness({ html, search: "?frame=1" });
  h.win.parent = { postMessage: () => {} };
  start(h);
  assert.equal(h.live().length, 1);
  h.listeners.message.forEach((fn) => fn({ data: "qa:close", source: h.win.parent, origin: "https://dev.alpha.example.test" }));
  assert.equal(h.live().length, 0);
});

test("a framed page asks with the frame marker, so what it draws keeps it", async () => {
  const html = FIX("page.html").replace("<body data-qa-origins", '<body class="qa-framed" data-qa-framed="1" data-qa-origins');
  const h = harness({ html, search: "?frame=1&tab=p-p1" });
  h.win.parent = { postMessage: () => {} };
  start(h);
  changeTo(h, "fragment_changed.html");
  await h.tick();
  assert.deepEqual(h.fetched, ["/view/version?frame=1", "/view/board?tab=p-p1&frame=1"]);
});

test("the service not answering backs the asking off to its ceiling and the first good answer brings it back; nothing is drawn", async () => {
  const h = start(harness());
  h.answers.version = () => "throw";
  const waits = [await h.tick()];
  for (let i = 0; i < 5; i += 1) waits.push(await h.tick());
  assert.deepEqual(waits, [20000, 40000, 80000, 120000, 120000, 120000]);
  assert.match(h.doc.querySelector("[data-qa-heard]").textContent, /could not reach this service/);
  assert.deepEqual(units(h.doc, "p-p1"), ["t-ACM-1", "t-ACM-2"]);
  h.answers.version = () => ({ status: 500, body: "" });
  assert.equal(await h.tick(), 120000);
  changeTo(h, "fragment_same.html");
  h.answers.version = () => ({ status: 200, body: JSON.stringify({ version: current(h.doc).version, ages: 6000000, heard: "Heard from the board 3 minutes ago.", board_ok: true, signed_in: true }) });
  await h.tick();
  assert.equal(h.live()[0].ms, 20000);
  assert.equal(h.doc.querySelector("[data-qa-heard]").textContent, "Heard from the board 3 minutes ago.");
});

test("the board not answering: the page says so in the service's words and keeps its period (the service's own reads back off)", async () => {
  const h = start(harness());
  h.answers.version = () => ({ status: 200, body: JSON.stringify({ version: current(h.doc).version, ages: 6000000, heard: "The board has not answered: it was last heard from 4 minutes ago.", board_ok: false, signed_in: true }) });
  await h.tick();
  assert.equal(h.live()[0].ms, 20000);
  assert.equal(h.doc.querySelector("[data-qa-heard]").textContent, "The board has not answered: it was last heard from 4 minutes ago.");
});

test("a failed fragment draws nothing and keeps the version, so the next ask tries again", async () => {
  const h = start(harness());
  changeTo(h, "fragment_changed.html");
  h.answers.board = () => "throw";
  await h.tick();
  assert.deepEqual(units(h.doc, "p-p1"), ["t-ACM-1", "t-ACM-2"]);
  assert.notEqual(current(h.doc).version, versionOf("fragment_changed.html"));
  changeTo(h, "fragment_changed.html");
  await h.tick();
  assert.deepEqual(units(h.doc, "p-p1"), ["t-ACM-2", "t-ACM-3"]);
});

test("signed out: the page says so once, with the sign-in link, stops asking, and keeps what was typed", async () => {
  const h = start(harness());
  const box = type(h.doc, "note-t-ACM-1", "do not lose me");
  h.answers.version = () => ({ status: 401, body: JSON.stringify({ signed_in: false }) });
  await h.tick();
  assert.equal(h.live().length, 0);
  assert.match(said(h.doc), /signed out/);
  const link = h.doc.querySelector("[data-qa-said] a");
  assert.equal(link.getAttribute("href"), "/signin");
  assert.equal(link.getAttribute("target"), "_blank");
  assert.equal(box.value, "do not lose me");
});

test("the switch turned off while the page is open: it stops asking and says to reload", async () => {
  const h = start(harness());
  h.answers.version = () => ({ status: 404, body: "<!doctype html>" });
  await h.tick();
  assert.equal(h.live().length, 0);
  assert.match(h.doc.querySelector("[data-qa-heard]").textContent, /reload/);
});

test("an age that changed is drawn again where no one is busy, and is neither announced nor marked where someone is", async () => {
  const h = start(harness());
  type(h.doc, "note-t-ACM-1", "busy here");
  const aged = FIX("fragment_same.html").replace(/(data-qa-unit="t-ACM-(?:1|2)" data-qa-fp="[0-9a-f]+\.)[0-9a-f]+/g, "$1aaaaaaaaaaaaaaaa")
    .replace(/Waiting (\d+) days?\./g, "Waiting 99 days.");
  h.answers.version = () => ({ status: 200, body: JSON.stringify({ version: current(h.doc).version, ages: 6000001, heard: "", board_ok: true, signed_in: true }) });
  h.answers.board = () => ({ status: 200, body: aged });
  await h.tick();
  assert.match(unit(h.doc, "t-ACM-2").textContent, /Waiting 99 days/);
  assert.doesNotMatch(unit(h.doc, "t-ACM-1").textContent, /Waiting 99 days/);
  assert.equal(unit(h.doc, "t-ACM-1").querySelector(".qa-newer"), null);
  assert.equal(said(h.doc), "");
});

test("the page does not jump: what was in view stays where it was when something above it changes", async () => {
  const h = start(harness());
  // Each unit is 100 high, one below the other, in the order they are in the page; the window shows from 150 down.
  const order = () => h.doc.querySelectorAll("[data-qa-unit]").filter((one) => !one.closest("[hidden]"));
  const original = dom.Element.prototype.getBoundingClientRect;
  dom.Element.prototype.getBoundingClientRect = function () {
    const at = order().indexOf(this.closest("[data-qa-unit]") || this);
    return { top: at * 100 - 150, bottom: at * 100 - 50, left: 0, right: 0, width: 0, height: 100 };
  };
  changeTo(h, "fragment_changed.html");
  try { await h.tick(); } finally { dom.Element.prototype.getBoundingClientRect = original; }
  // ACM-2 was second (top 100 - 150 = -50: the first in view is ACM-2... the anchor is the first unit whose bottom is in view).
  assert.deepEqual(h.scrolled, [-100]);
});
