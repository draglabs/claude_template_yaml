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

// What a form sends: its named boxes, as the browser's FormData gives them.
class FieldsOf {
  constructor(form) {
    this.items = form.querySelectorAll("input, textarea").filter((one) => one.name && !((one.type === "checkbox" || one.type === "radio") && !one.checked))
      .map((one) => [one.name, one.value]);
  }
  append(name, value) { this.items.push([name, value]); }
  [Symbol.iterator]() { return this.items[Symbol.iterator](); }
}

function harness(options = {}) {
  const html = options.html || FIX("page.html");
  const doc = dom.page(html);
  const timers = [];
  const fetched = [];
  const replaced = [];
  const scrolled = [];
  const listeners = {};
  const asked = [];
  const answers = {
    version: options.version || (() => ({ status: 200, body: JSON.stringify({ version: current(doc).version, ages: Number(current(doc).ages), heard: "Heard from the board less than a minute ago.", board_ok: true, signed_in: true }) })),
    board: options.board || (() => ({ status: 200, body: FIX("fragment_same.html") })),
    post: options.post || (() => ({ status: 200, body: "" })),
  };
  const clock = { now: 0 };
  const win = {
    document: doc, location: { search: options.search || "?tab=p-p1" }, history: { replaceState: (s, t, url) => replaced.push(url) },
    DOMParser: dom.DOMParser, FormData: FieldsOf, URLSearchParams,
    setTimeout: (fn, ms) => { const one = { fn, ms, at: clock.now + ms, cleared: false, ran: false }; timers.push(one); return one; },
    clearTimeout: (one) => { if (one) one.cleared = true; },
    scrollBy: (x, y) => scrolled.push(y),
    addEventListener: (type, fn) => { (listeners[type] = listeners[type] || []).push(fn); },
    fetch: (url, init) => {
      fetched.push(url);
      asked.push([url, clock.now]);
      const which = url.startsWith("/view/version") ? "version" : url.startsWith("/view/board") ? "board" : init && init.method === "POST" ? "post" : "other";
      // A held watch's /section asks: an empty answer unless the test sets answers.other.
      if (which === "other" && !answers.other) return Promise.resolve({ ok: true, status: 200, text: () => Promise.resolve("") });
      let answer;
      try { answer = answers[which](url, init); } catch (e) { return Promise.reject(e); }
      if (answer === "throw") return Promise.reject(new Error("network"));
      // An answer still on its way (W-J9): a promise of the answer, or of "throw" for a request that fails once it is out.
      if (answer && typeof answer.then === "function") {
        return answer.then((late) => {
          if (late === "throw") throw new Error("network");
          return { ok: late.status >= 200 && late.status < 300, status: late.status, redirected: false, url, text: () => Promise.resolve(late.body) };
        });
      }
      return Promise.resolve({ ok: answer.status >= 200 && answer.status < 300, status: answer.status,
                               redirected: Boolean(answer.redirected), url: answer.url || url,
                               json: () => Promise.resolve(JSON.parse(answer.body)), text: () => Promise.resolve(answer.body) });
    },
  };
  win.parent = win;
  // The timers waiting, soonest first (in the order they were set, among equals): the page's own clock is this harness's.
  const live = () => timers.filter((one) => !one.cleared && !one.ran).sort((a, b) => a.at - b.at);
  const tick = async () => {
    const next = live()[0];
    assert.ok(next, "a timer is waiting");
    next.ran = true;
    clock.now = Math.max(clock.now, next.at);
    next.fn();
    await settle();
    return next.ms;
  };
  // Runs every timer due within `ms` from now, in order, and moves the clock there.
  const wait = async (ms) => {
    const until = clock.now + ms;
    for (let next = live()[0]; next && next.at <= until; next = live()[0]) await tick();
    clock.now = until;
  };
  return { doc, win, timers, fetched, asked, replaced, scrolled, listeners, answers, live, tick, wait, clock };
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
// A unit held back is marked on itself (an attribute: no line is put in it); the one button that draws the newer state is in the foot bar.
function isMarked(el) { return el.hasAttribute("data-qa-newer"); }
function showButton(doc) { return doc.querySelector("[data-qa-lines] button"); }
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
  assert.ok(isMarked(held));
  assert.equal(showButton(h.doc).textContent, "Show the newer state");
  assert.equal(showButton(h.doc).getAttribute("type"), "button");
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
  assert.equal(isMarked(unit(h.doc, "t-ACM-1")), false);
});

test("Show the newer state draws it at once and keeps what he typed in the new box, with focus on it", async () => {
  const h = start(harness());
  type(h.doc, "note-t-ACM-1", "keep this");
  changeTo(h, "fragment_back.html");
  await h.tick();
  showButton(h.doc).click();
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
  showButton(h.doc).click();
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
  await h.wait(20000);
  assert.equal(h.doc.getElementById("note-new"), box);
  assert.equal(box.value, "a new idea");
  assert.ok(isMarked(unit(h.doc, "new")));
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
    assert.equal(isMarked(held), how !== "flight", how);     // W-J9: one with a press on its way is not said to be held back; drawn when it answers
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
  // W-H7 fix 3: the ages were covered while it was hidden, so the answer is followed by one draw, which gives them afresh.
  assert.deepEqual(h.fetched, ["/view/version", "/view/board?tab=p-p1"]);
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
  await h.wait(20000 + 40000 + 80000 + 120000 * 3);
  const at = h.asked.filter((one) => one[0].startsWith("/view/version")).map((one) => one[1]);
  assert.deepEqual(at.map((one, i) => one - (at[i - 1] || 0)), [20000, 40000, 80000, 120000, 120000, 120000]);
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
  assert.equal(isMarked(unit(h.doc, "t-ACM-1")), false);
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

// --- W-H7 fix 1: the status lines are true at every moment they are shown (QA's F1 and its polish) ---

function heldLine(doc) { const line = doc.querySelector("[data-qa-held]"); return line ? line.textContent : "(no held line)"; }
function barText(doc) { return said(doc) + " " + heldLine(doc); }
function config(doc) { return JSON.parse(doc.getElementById("qa-refresh").getAttribute("data-qa-refresh")); }
// Every value written to the live region from now on, in order: what a screen reader would be told (an empty one is a silent clear).
function watchSaid(doc) {
  const region = doc.querySelector("[data-qa-said]");
  const writes = [];
  const real = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(Object.getPrototypeOf(region)), "textContent");
  Object.defineProperty(region, "textContent", { get() { return real.get.call(this); }, set(v) { writes.push(String(v)); real.set.call(this, v); } });
  return writes;
}
function actsAnswer(name, key, sentence) {
  const block = new RegExp('<div class="qa-acts" id="acts-' + key + '"[\\s\\S]*?\\n</div>').exec(FIX(name))[0];
  return block.replace(/(<div class="qa-acts"[^>]*>)/, '$1  <p class="qa-result" role="status" tabindex="-1">' + sentence + "</p>\n");
}
async function leave(h, id) { const box = h.doc.getElementById(id); box.value = ""; box.focus(); box.blur(); await h.wait(0); }

test("F1, two held sections: the held line counts what is held now, and is empty when the last is released", async () => {
  const h = start(harness());
  h.doc.getElementById("note-t-ACM-1").value = "one";
  h.doc.getElementById("note-t-ACM-2").value = "two";
  changeTo(h, "fragment_back.html");
  await h.tick();
  assert.match(said(h.doc), /2 are held back while you are in them\./);
  assert.equal(heldLine(h.doc), "");
  const writes = watchSaid(h.doc);
  await leave(h, "note-t-ACM-1");
  assert.equal(heldLine(h.doc), "1 ticket is held back while you are in it.");
  assert.doesNotMatch(said(h.doc), /held back/);
  await leave(h, "note-t-ACM-2");
  assert.equal(heldLine(h.doc), "");
  assert.ok(writes.every((one) => one === ""), JSON.stringify(writes));
});

for (const way of ["leaving it", "a finished send", "closing the opener", "Show the newer state"]) {
  test("F1, released by " + way + ": the held words go at once", async () => {
    const h = start(harness());
    const box = h.doc.getElementById("note-t-ACM-2");
    if (way === "closing the opener") unit(h.doc, "t-ACM-2").querySelector("details").open = true;
    else box.value = "words";
    changeTo(h, "fragment_changed.html");
    await h.tick();
    assert.equal(barText(h.doc).split("held back").length - 1, 1, way);
    if (way === "leaving it") await leave(h, "note-t-ACM-2");
    if (way === "closing the opener") {
      const opener = unit(h.doc, "t-ACM-2").querySelector("details");
      opener.open = false;
      opener.dispatchEvent({ type: "toggle", target: opener });
      await h.wait(0);
    }
    if (way === "Show the newer state") { showButton(h.doc).click(); await settle(); }
    if (way === "a finished send") {
      h.answers.post = () => ({ status: 200, body: actsAnswer("fragment_changed.html", "t-ACM-2", "Note saved.") });
      const form = box.closest("form");
      h.doc.dispatchEvent({ type: "submit", target: form, submitter: form.querySelector('button[value="save"]') });
      box.value = "";
      await settle();
      await h.wait(0);
    }
    assert.equal(isMarked(unit(h.doc, "t-ACM-2")), false, way);
    assert.equal(heldLine(h.doc), "", way);
    assert.doesNotMatch(said(h.doc), /held back/, way);
  });
}

test("F1, a release that comes with a new change: the line says the new change, and nothing held", async () => {
  const h = start(harness());
  h.doc.getElementById("note-t-ACM-2").value = "words";
  changeTo(h, "fragment_changed.html");
  await h.tick();
  const box = h.doc.getElementById("note-t-ACM-2");
  box.value = "";
  box.focus();
  box.blur();
  changeTo(h, "fragment_back.html");
  await h.wait(20000);
  assert.match(said(h.doc), /arrived/);
  assert.doesNotMatch(said(h.doc), /held back/);
  assert.equal(heldLine(h.doc), "");
});

test("the live line states a change once and is cleared, silently, the stated while after", async () => {
  const h = start(harness());
  const keep = config(h.doc).said_ms;
  assert.equal(typeof keep, "number");
  changeTo(h, "fragment_changed.html");
  await h.tick();
  assert.match(said(h.doc), /arrived/);
  h.answers.version = () => ({ status: 200, body: JSON.stringify({ version: versionOf("fragment_changed.html"), ages: 6000000, heard: "Heard from the board less than a minute ago.", board_ok: true, signed_in: true }) });
  await h.wait(keep - 1);
  assert.match(said(h.doc), /arrived/);
  await h.wait(1);
  assert.equal(said(h.doc), "");
});

test("polish 2: after a note is saved on a held section, focus on its result sentence does not keep it held", async () => {
  const h = start(harness());
  const box = type(h.doc, "note-t-ACM-2", "saving this");
  changeTo(h, "fragment_changed.html");
  await h.tick();
  h.answers.post = () => ({ status: 200, body: actsAnswer("fragment_same.html", "t-ACM-2", "Note saved. It is a draft.") });
  const form = box.closest("form");
  h.doc.dispatchEvent({ type: "submit", target: form, submitter: form.querySelector('button[value="save"]') });
  await settle();
  await h.wait(0);
  const now = unit(h.doc, "t-ACM-2");
  assert.equal(isMarked(now), false);
  assert.match(now.textContent, /try two, again/);
  assert.ok(h.doc.activeElement.matches(".qa-result"), "focus rests on the result sentence: " + h.doc.activeElement.tagName);
  assert.ok(now.contains(h.doc.activeElement));
  await h.wait(300000);
  assert.equal(isMarked(unit(h.doc, "t-ACM-2")), false);
});

test("polish 1: a board that stops answering, and answers again, is told once each, politely", async () => {
  const h = start(harness());
  const writes = watchSaid(h.doc);
  const answer = (ok) => () => ({ status: 200, body: JSON.stringify({ version: current(h.doc).version, ages: 6000000, heard: ok ? "Heard from the board less than a minute ago." : "The board has not answered: it was last heard from 2 minutes ago.", board_ok: ok, signed_in: true }) });
  h.answers.version = answer(false);
  await h.wait(60000);
  assert.deepEqual(writes.filter(Boolean), ["The board has stopped answering. This page keeps asking, and will say when it answers again."]);
  h.answers.version = answer(true);
  await h.wait(20000);
  assert.deepEqual(writes.filter(Boolean).slice(1), ["The board is answering again."]);
});

test("polish 1: the service not answering, and answering again, is told once each", async () => {
  const h = start(harness());
  const writes = watchSaid(h.doc);
  const good = h.answers.version;
  h.answers.version = () => "throw";
  await h.wait(20000 + 40000 + 80000);
  assert.deepEqual(writes.filter(Boolean), ["This page cannot reach this service just now. It keeps trying, and will say when it can again."]);
  h.answers.version = good;
  await h.wait(120000);
  assert.deepEqual(writes.filter(Boolean).slice(1), ["This page reaches this service again."]);
});

test("polish 1: the switch turned off is told in the live line", async () => {
  const h = start(harness());
  h.answers.version = () => ({ status: 404, body: "<!doctype html>" });
  await h.tick();
  assert.match(said(h.doc), /no longer looks for changes by itself/);
});

test("polish 4: the signed-out sentence says what happens: sign-in opens in a new tab, and this page's forms will not send after it", async () => {
  const h = start(harness());
  h.answers.version = () => ({ status: 401, body: JSON.stringify({ signed_in: false }) });
  await h.tick();
  const words = said(h.doc);
  assert.doesNotMatch(words, /copy it before you sign in again/);
  assert.match(words, /still on this page/);
  assert.match(words, /new tab/);
  assert.match(words, /forms on this page will not send/);
});

// --- W-H7 fix 3 (QA 7a): no line claims a freshness that is no longer true, in any state where the page does not ask ---

function freshness(doc) {
  return { heard: doc.querySelector("[data-qa-heard]").textContent, read: doc.querySelector("[data-qa-read]").textContent };
}
const CLAIMS = /(Heard from the board|Read) (less than a minute|\d+ (minute|hour|day)s?) ago/;

for (const [state, answer] of [["signed out", { status: 401, body: JSON.stringify({ signed_in: false }) }],
                               ["the switch turned off", { status: 404, body: "<!doctype html>" }],
                               ["the service not answering", "throw"]]) {
  test("7a, " + state + ": for ten minutes no line claims the board was heard from or read a while ago", async () => {
    const h = start(harness());
    assert.match(freshness(h.doc).read, CLAIMS);
    h.answers.version = () => answer;
    await h.tick();
    for (let minute = 0; minute <= 10; minute += 1) {
      const now = freshness(h.doc);
      assert.doesNotMatch(now.heard, CLAIMS, state + " at minute " + minute);
      assert.doesNotMatch(now.read, CLAIMS, state + " at minute " + minute);
      await h.wait(60000);
    }
  });
}

test("7a, hidden and shown again: until the next answer no line claims freshness; the answer's words then stand", async () => {
  const h = start(harness());
  h.doc.visibilityState = "hidden";
  h.doc.dispatchEvent({ type: "visibilitychange" });
  await h.wait(600000);
  h.answers.version = () => ({ status: 200, body: JSON.stringify({ version: current(h.doc).version, ages: 6000000, heard: "Heard from the board 2 minutes ago.", read: "Read 2 minutes ago.", board_ok: true, signed_in: true }) });
  h.doc.visibilityState = "visible";
  h.doc.dispatchEvent({ type: "visibilitychange" });
  assert.doesNotMatch(freshness(h.doc).heard, CLAIMS);          // asked again, not answered yet
  assert.doesNotMatch(freshness(h.doc).read, CLAIMS);
  await settle();
  // The answer's heard line, and the head as the draw that follows it gives it: each true when it came.
  assert.equal(freshness(h.doc).heard, "Heard from the board 2 minutes ago.");
  assert.equal(freshness(h.doc).read, /<span data-qa-read>([^<]*)<\/span>/.exec(FIX("fragment_same.html"))[1]);
});

test("7a, while asking, the head's read line is re-worded at every answer", async () => {
  const h = start(harness());
  h.answers.version = () => ({ status: 200, body: JSON.stringify({ version: current(h.doc).version, ages: 6000000, heard: "Heard from the board 4 minutes ago.", read: "Read 4 minutes ago.", board_ok: true, signed_in: true }) });
  await h.tick();
  assert.equal(freshness(h.doc).read, "Read 4 minutes ago.");
});

// --- W-H7 fix 3 (QA 7b): a note saved from the section of a ticket that left ---

async function goneWithText(h, text) {
  const box = type(h.doc, "note-t-ACM-1", text);
  changeTo(h, "fragment_changed.html");                        // ACM-1 has left the board
  await h.tick();
  assert.ok(unit(h.doc, "t-ACM-1").hasAttribute("data-qa-gone"));
  return box;
}
function saveFrom(h, id) {
  const form = h.doc.getElementById(id).closest("form");
  h.doc.dispatchEvent({ type: "submit", target: form, submitter: form.querySelector('button[value="save"]') });
}

test("7b, QA's steps: Save note in a ticket that left says it IN that section, empties it, keeps focus there, and offers the way to the note", async () => {
  const h = start(harness());
  await goneWithText(h, "typed as it left");
  const top = h.doc.getElementById("acts-top").textContent;
  h.answers.post = () => ({ status: 200, body: FIX("answer_saved_gone.html") });
  saveFrom(h, "note-t-ACM-1");
  await settle();
  const kept = unit(h.doc, "t-ACM-1");
  assert.ok(kept, "the section is still there, saying what happened");
  assert.match(kept.textContent, /saved as a draft/);
  assert.equal(h.doc.getElementById("acts-top").textContent, top);          // not thrown to the top of the page
  assert.ok(kept.contains(h.doc.activeElement) && h.doc.activeElement.matches(".qa-result"), "focus on the sentence in the section");
  assert.ok(!kept.querySelector("textarea"));                      // its text is a kept draft now: no box, nothing to lose
  assert.ok(!kept.querySelector("form"));                          // so no second Save from here
  const show = kept.querySelector("button[data-qa-show-orphans]");
  assert.ok(show);
  assert.match(show.textContent, /Notes on tickets that are no longer waiting/);
  show.click();
  await settle();
  assert.equal(h.doc.querySelector('a[aria-current="page"]').getAttribute("data-qa-tab"), "planning");
  assert.ok(h.doc.activeElement === h.doc.getElementById("acts-orphans"), "focus on the notes block");
});

test("7b, the section goes when he leaves it, and the live line says where the note is", async () => {
  const h = start(harness());
  await goneWithText(h, "typed as it left");
  h.answers.post = () => ({ status: 200, body: FIX("answer_saved_gone.html") });
  saveFrom(h, "note-t-ACM-1");
  await settle();
  assert.ok(unit(h.doc, "t-ACM-1"));
  await h.wait(30000);
  assert.ok(unit(h.doc, "t-ACM-1"), "kept while focus rests in it");
  h.doc.activeElement.blur();
  await h.wait(0);
  assert.ok(!unit(h.doc, "t-ACM-1"), "the section has gone");
  assert.match(said(h.doc), /Notes on tickets that are no longer waiting/);
});

test("7b, a save the service refused keeps the text in the box and the section as it was", async () => {
  const h = start(harness());
  const box = await goneWithText(h, "must not be lost");
  const refused = FIX("answer_saved_gone.html").replace(" data-qa-draft-saved", "")
    .replace(/<p class="qa-result"[^>]*>[^<]*<\/p>/, '<p class="qa-result" role="status" tabindex="-1">You already hold 50 notes on tickets this page could not confirm, so this one was not saved.</p>');
  h.answers.post = () => ({ status: 200, body: refused });
  saveFrom(h, "note-t-ACM-1");
  await settle();
  assert.ok(h.doc.getElementById("note-t-ACM-1") === box, "the same box");
  assert.equal(box.value, "must not be lost");
  assert.ok(unit(h.doc, "t-ACM-1").querySelector(".qa-newer"));
});

// --- W-H7 fix 4 (QA on cb55adf) ---

// 1. A held press that settles after the page's held watch has run out.
const HELD_PAGE = () => FIX("page.html").replace('<div class="qa-acts" id="acts-t-ACM-1" tabindex="-1"', '<div class="qa-acts" id="acts-t-ACM-1" tabindex="-1" data-qa-pending="held"');
const WATCH_RUN_OUT_MS = api.HELD_DELAYS_MS.reduce((sum, one) => sum + one, 0) + 1000;
function watchLineOf(doc, key) { const line = doc.getElementById("acts-" + key).querySelector(".qa-watch"); return line ? line.textContent : ""; }

test("fix 4/1, switch on: after the held watch has run out the line does not tell him to reload, as the page keeps looking", async () => {
  const h = start(harness({ html: HELD_PAGE() }));
  assert.match(watchLineOf(h.doc, "t-ACM-1"), /asking the board again by itself/);
  await h.wait(WATCH_RUN_OUT_MS);
  assert.doesNotMatch(watchLineOf(h.doc, "t-ACM-1"), /reload/);
  assert.match(watchLineOf(h.doc, "t-ACM-1"), /looking for changes/);
  assert.match(watchLineOf(h.doc, "t-ACM-1"), /how .*ended/);
});

test("fix 4/1, switch off: after the held watch has run out the line still says W-H4's sentence", async () => {
  const html = HELD_PAGE().replace(/<!-- refresh -->[\s\S]*?<!-- \/refresh -->/, "");
  const h = start(harness({ html }));
  await h.wait(WATCH_RUN_OUT_MS);
  assert.equal(watchLineOf(h.doc, "t-ACM-1"), api.STOPPED);
  assert.equal(api.STOPPED, "This page has stopped asking the board; reload it to ask again.");
});

for (const [outcome, sentence] of [["landed", "Sent, with your note."],
                                   ["did not reach", "The press did not reach the board. Nothing was changed; press it again."]]) {
  test("fix 4/1, switch on: a held press that settles (" + outcome + ") after the held watch ran out is drawn by the poll, with its words", async () => {
    const h = start(harness({ html: HELD_PAGE() }));
    await h.wait(WATCH_RUN_OUT_MS);
    const asked = h.fetched.length;
    h.answers.other = (url) => ({ status: 200, body: /\/section\?key=t-ACM-1&held=1/.test(url) ? actsAnswer("fragment_back.html", "t-ACM-1", sentence) : "" });
    changeTo(h, "fragment_back.html");                         // the store settled it: the version moved, the fragment has it unheld
    await h.wait(20000);
    assert.ok(h.fetched.slice(asked).some((url) => /^\/section\?key=t-ACM-1&held=1/.test(url)), JSON.stringify(h.fetched.slice(asked)));
    const acts = h.doc.getElementById("acts-t-ACM-1");
    assert.match(acts.textContent, new RegExp(sentence.replace(/[.]/g, "\\.")));
    assert.equal(acts.hasAttribute("data-qa-pending"), false);
    assert.equal(acts.querySelector(".qa-watch"), null);
  });
}

test("fix 4/1, switch on: a settled held press that cannot be drawn now (he is in it) is tried again at the next ask", async () => {
  const h = start(harness({ html: HELD_PAGE() }));
  await h.wait(WATCH_RUN_OUT_MS);
  h.doc.getElementById("note-t-ACM-1").value = "busy here";
  h.answers.other = () => ({ status: 200, body: actsAnswer("fragment_back.html", "t-ACM-1", "Sent, with your note.") });
  changeTo(h, "fragment_back.html");
  await h.wait(20000);
  assert.equal(h.doc.getElementById("acts-t-ACM-1").getAttribute("data-qa-pending"), "held");
  h.doc.getElementById("note-t-ACM-1").value = "";
  await h.wait(20000);
  assert.match(h.doc.getElementById("acts-t-ACM-1").textContent, /Sent, with your note\./);
});

test("fix 4/1, switch on: while the held watch still runs, the poll leaves a held block to it, as before", async () => {
  const h = start(harness({ html: HELD_PAGE() }));
  const acts = h.doc.getElementById("acts-t-ACM-1");
  h.answers.other = () => ({ status: 200, body: "" });
  changeTo(h, "fragment_back.html");
  await h.wait(20000);
  assert.equal(h.doc.getElementById("acts-t-ACM-1"), acts);
});

test("fix 4/1, switch on: when the page itself stops asking (signed out) the held line says W-H4's sentence again", async () => {
  const h = start(harness({ html: HELD_PAGE() }));
  await h.wait(WATCH_RUN_OUT_MS);
  assert.doesNotMatch(watchLineOf(h.doc, "t-ACM-1"), /reload/);
  h.answers.version = () => ({ status: 401, body: JSON.stringify({ signed_in: false }) });
  await h.wait(20000);
  assert.equal(watchLineOf(h.doc, "t-ACM-1"), api.STOPPED);
});

// 2. Closing an opener releases its section, focus resting on the closed summary.
function holdByOpener(h) {
  const opener = unit(h.doc, "t-ACM-2").querySelector("details");
  opener.open = true;
  const summary = opener.querySelector("summary");
  summary.focus();
  return { opener, summary };
}
async function closeOpener(h, opener) {
  opener.open = false;
  opener.dispatchEvent({ type: "toggle", target: opener });
  await h.wait(0);
}

test("fix 4/2, QA's steps: an opener closed with focus left on its summary releases the section, focus on the same summary drawn again", async () => {
  const h = start(harness());
  const { opener } = holdByOpener(h);
  changeTo(h, "fragment_changed.html");
  await h.tick();
  assert.ok(isMarked(unit(h.doc, "t-ACM-2")), "held while the opener is open");
  assert.match(said(h.doc), /held back while you are in it/);           // the change, said once
  const writes = watchSaid(h.doc);
  await closeOpener(h, opener);
  const now = unit(h.doc, "t-ACM-2");
  assert.equal(isMarked(now), false);
  assert.match(now.textContent, /try two, again/);
  assert.equal(h.doc.activeElement, now.querySelector("summary"), "focus on the same opener's summary: " + h.doc.activeElement.tagName);
  assert.equal(heldLine(h.doc), "");
  await h.wait(20000);
  assert.ok(writes.every((one) => one === ""), "nothing said again: " + JSON.stringify(writes));
});

test("fix 4/2: focus on a closed opener's summary does not hold a section back from a draw; the focus goes to the drawn summary", async () => {
  const h = start(harness());
  unit(h.doc, "t-ACM-2").querySelector("summary").focus();
  changeTo(h, "fragment_changed.html");
  await h.tick();
  const now = unit(h.doc, "t-ACM-2");
  assert.equal(isMarked(now), false);
  assert.match(now.textContent, /try two, again/);
  assert.equal(h.doc.activeElement, now.querySelector("summary"));
});

test("fix 4/2: the same summary is found again when it is not the first: the inner opener's", async () => {
  const h = start(harness());
  const inner = unit(h.doc, "t-ACM-2").querySelectorAll("summary")[1];
  inner.focus();
  changeTo(h, "fragment_changed.html");
  await h.tick();
  const now = unit(h.doc, "t-ACM-2");
  assert.match(now.textContent, /try two, again/);
  assert.equal(h.doc.activeElement, now.querySelectorAll("summary")[1]);
});

test("fix 4/2: focus in an open opener, on its summary or on an inner one, still holds the section", async () => {
  for (const which of [0, 1]) {
    const h = start(harness());
    const outer = unit(h.doc, "t-ACM-2").querySelector("details");
    outer.open = true;
    unit(h.doc, "t-ACM-2").querySelectorAll("summary")[which].focus();
    changeTo(h, "fragment_changed.html");
    await h.tick();
    outer.dispatchEvent({ type: "toggle", target: outer });
    await h.wait(0);
    assert.ok(isMarked(unit(h.doc, "t-ACM-2")), "summary " + which);
    assert.doesNotMatch(unit(h.doc, "t-ACM-2").textContent, /try two, again/);
  }
});

test("fix 4/2: a closed opener with text in the notes box, or with the notes box focused, still holds the section", async () => {
  for (const how of ["text", "focus"]) {
    const h = start(harness());
    const { opener } = holdByOpener(h);
    const box = h.doc.getElementById("note-t-ACM-2");
    if (how === "text") box.value = "half a thought";
    changeTo(h, "fragment_changed.html");
    await h.tick();
    if (how === "focus") box.focus();
    await closeOpener(h, opener);
    assert.ok(isMarked(unit(h.doc, "t-ACM-2")), how);
    assert.doesNotMatch(unit(h.doc, "t-ACM-2").textContent, /try two, again/, how);
  }
});

// 3. While the tab is hidden it says nothing about asking again.
test("fix 4/3: while hidden the page says it is not asking, and nothing about asking again", async () => {
  const h = start(harness());
  h.doc.visibilityState = "hidden";
  h.doc.dispatchEvent({ type: "visibilitychange" });
  const heard = h.doc.querySelector("[data-qa-heard]").textContent;
  assert.match(heard, /^Not asking while hidden/);
  assert.match(heard, /may be old/);
  assert.doesNotMatch(heard, /asking again/i);
  await h.wait(600000);
  assert.doesNotMatch(h.doc.querySelector("[data-qa-heard]").textContent, /asking again/i);
  assert.deepEqual(h.fetched, []);
  h.answers.version = () => ({ status: 200, body: JSON.stringify({ version: current(h.doc).version, ages: 6000000, heard: "Heard from the board 2 minutes ago.", board_ok: true, signed_in: true }) });
  h.doc.visibilityState = "visible";
  h.doc.dispatchEvent({ type: "visibilitychange" });
  assert.match(h.doc.querySelector("[data-qa-heard]").textContent, /^Asking again/);     // between coming back and the first answer
  await settle();
  assert.equal(h.doc.querySelector("[data-qa-heard]").textContent, "Heard from the board 2 minutes ago.");
});

// --- W-H7 fix 5 (QA on 5a1c60c) ---

// 2. A hidden tab asks nothing, the held watch included; no sentence says it is asking while hidden.
function hide(h) { h.doc.visibilityState = "hidden"; h.doc.dispatchEvent({ type: "visibilitychange" }); }
function show(h) { h.doc.visibilityState = "visible"; h.doc.dispatchEvent({ type: "visibilitychange" }); }
const heldAsks = (h) => h.fetched.filter((url) => /^\/section\?key=t-ACM-1&held=1/.test(url)).length;
const ASKING_CLAIM = /asking the board again by itself|keeps looking|is asking again|keeps asking/;

test("fix 5/2, switch on: while hidden the page asks nothing, the held watch included; coming back asks the poll and the held block at once", async () => {
  const h = start(harness({ html: HELD_PAGE() }));
  await h.wait(api.HELD_DELAYS_MS[0] + 1000);
  assert.equal(heldAsks(h), 1);
  const before = h.fetched.length;
  hide(h);
  await h.wait(600000);
  assert.deepEqual(h.fetched.slice(before), []);
  show(h);
  await settle();
  const back = h.fetched.slice(before);
  assert.ok(back.some((url) => url.startsWith("/view/version")), JSON.stringify(back));
  assert.ok(back.some((url) => /^\/section\?key=t-ACM-1&held=1/.test(url)), JSON.stringify(back));
});

test("fix 5/2, switch on: time hidden does not use up the held watch's asks; it goes on from where it was", async () => {
  const h = start(harness({ html: HELD_PAGE() }));
  await h.wait(26000);                                                       // asks at 5, 15 and 25 seconds
  assert.equal(heldAsks(h), 3);
  hide(h);
  await h.wait(3600000);
  assert.equal(heldAsks(h), 3);
  show(h);
  await settle();                                                           // the two asks of coming back are answered
  await h.wait(WATCH_RUN_OUT_MS + 60000);
  assert.equal(heldAsks(h), api.HELD_DELAYS_MS.length);                     // the ask on coming back is the one that was due: no more, no fewer
  assert.match(watchLineOf(h.doc, "t-ACM-1"), /keeps looking for changes/);
});

test("fix 5/2, switch on: hidden, the held line says the page has stopped while it is not in front and will ask again; back, it says it is asking", async () => {
  const h = start(harness({ html: HELD_PAGE() }));
  await h.wait(6000);
  assert.equal(watchLineOf(h.doc, "t-ACM-1"), api.WATCHING);
  hide(h);
  assert.match(watchLineOf(h.doc, "t-ACM-1"), /has stopped asking the board about this press while it is not in front/);
  assert.match(watchLineOf(h.doc, "t-ACM-1"), /will ask again when it is/);
  assert.doesNotMatch(h.doc.body.textContent, ASKING_CLAIM);
  await h.wait(600000);
  assert.doesNotMatch(h.doc.body.textContent, ASKING_CLAIM);
  show(h);
  assert.equal(watchLineOf(h.doc, "t-ACM-1"), api.WATCHING);
});

test("fix 5/2, switch on: after the held watch has run out, hidden, the held line does not say it keeps looking; back, it does", async () => {
  const h = start(harness({ html: HELD_PAGE() }));
  await h.wait(WATCH_RUN_OUT_MS);
  const polled = watchLineOf(h.doc, "t-ACM-1");
  assert.match(polled, /keeps looking for changes/);
  hide(h);
  assert.match(watchLineOf(h.doc, "t-ACM-1"), /has stopped looking for changes while it is not in front/);
  assert.match(watchLineOf(h.doc, "t-ACM-1"), /how the press ended/);
  assert.doesNotMatch(h.doc.body.textContent, ASKING_CLAIM);
  show(h);
  assert.equal(watchLineOf(h.doc, "t-ACM-1"), polled);
});

test("fix 5/2, switch on: an answer that comes back after the tab was hidden says nothing of asking and sets no ask", async () => {
  const h = start(harness({ html: HELD_PAGE() }));
  h.answers.other = () => { delete h.answers.other; hide(h); return { status: 200, body: "" }; };     // hidden while the ask is out
  await h.wait(api.HELD_DELAYS_MS[0]);
  assert.equal(heldAsks(h), 1);
  assert.doesNotMatch(watchLineOf(h.doc, "t-ACM-1"), ASKING_CLAIM);
  await h.wait(600000);
  assert.equal(heldAsks(h), 1);
  show(h);
  await settle();
  assert.equal(heldAsks(h), 2);
  assert.equal(watchLineOf(h.doc, "t-ACM-1"), api.WATCHING);
});

test("fix 5/2, switch on: a press that settled while hidden is drawn on coming back, with its words", async () => {
  const h = start(harness({ html: HELD_PAGE() }));
  await h.wait(6000);
  hide(h);
  h.answers.other = (url) => ({ status: 200, body: /\/section\?key=t-ACM-1&held=1/.test(url) ? actsAnswer("fragment_back.html", "t-ACM-1", "Sent, with your note.") : "" });
  changeTo(h, "fragment_back.html");
  await h.wait(600000);
  assert.equal(h.doc.getElementById("acts-t-ACM-1").getAttribute("data-qa-pending"), "held");
  show(h);
  await settle();
  const acts = h.doc.getElementById("acts-t-ACM-1");
  assert.match(acts.textContent, /Sent, with your note\./);
  assert.equal(acts.hasAttribute("data-qa-pending"), false);
});

test("fix 5/2, switch off: the held watch asks while hidden exactly as today, and says it is asking", async () => {
  const html = HELD_PAGE().replace(/<!-- refresh -->[\s\S]*?<!-- \/refresh -->/, "");
  const h = start(harness({ html }));
  hide(h);
  await h.wait(api.HELD_DELAYS_MS[0] + 1000);
  assert.equal(heldAsks(h), 1);
  assert.equal(watchLineOf(h.doc, "t-ACM-1"), api.WATCHING);
  await h.wait(WATCH_RUN_OUT_MS);
  assert.equal(heldAsks(h), api.HELD_DELAYS_MS.length);
  assert.equal(watchLineOf(h.doc, "t-ACM-1"), api.STOPPED);
});

const FRAMED_HELD = () => HELD_PAGE().replace("<body data-qa-origins", '<body class="qa-framed" data-qa-framed="1" data-qa-origins');
function closeOverlay(h) { h.listeners.message.forEach((fn) => fn({ data: "qa:close", source: h.win.parent, origin: "https://dev.alpha.example.test" })); }

test("fix 5/2, switch on: the bubble's close stops the held watch too", async () => {
  const h = harness({ html: FRAMED_HELD(), search: "?frame=1" });
  h.win.parent = { postMessage: () => {} };
  start(h);
  await h.wait(api.HELD_DELAYS_MS[0] + 1000);
  assert.equal(h.fetched.filter((url) => /^\/section\?key=t-ACM-1&held=1&frame=1$/.test(url)).length, 1);
  closeOverlay(h);
  const before = h.fetched.length;
  await h.wait(600000);
  assert.deepEqual(h.fetched.slice(before), []);
});

test("fix 5/2, switch off: the bubble's close leaves the held watch as today (the bubble removes the frame)", async () => {
  const h = harness({ html: FRAMED_HELD().replace(/<!-- refresh -->[\s\S]*?<!-- \/refresh -->/, ""), search: "?frame=1" });
  h.win.parent = { postMessage: () => {} };
  start(h);
  await h.wait(api.HELD_DELAYS_MS[0] + 1000);
  closeOverlay(h);
  const before = h.fetched.length;
  await h.wait(30000);
  assert.ok(h.fetched.slice(before).some((url) => /held=1/.test(url)));
});

// 2, the spec owner's ruling: with the page asking, a held press shows only the page's own line, not the template's "Reload this page" sentence.
const ACTS_TEMPLATE = fs.readFileSync(path.join(__dirname, "..", "..", "qa", "templates", "_acts.html"), "utf8");
const HELD_WORDS = '<p class="qa-problem" role="status"><strong>Accept</strong> - pressed by presser on 1 Dec. The board has not said whether it landed.\n'
  + "    <strong>Do not press again:</strong> it was sent once and the board may still be applying it.\n"
  + "    Reload this page to ask the board again. If the board shows no sign of it two minutes after the service stopped waiting for it, the press button comes back here.\n"
  + '    You can look at <a href="https://board.example.test/ACM-1">ACM-1</a>.</p>';
const HELD_PRESS_PAGE = () => HELD_PAGE().replace(/(<div class="qa-acts" id="acts-t-ACM-1"[^>]*>)/, "$1" + HELD_WORDS);
const reloadOf = (doc) => doc.getElementById("acts-t-ACM-1").querySelector("[data-qa-reload]");

test("fix 5/2 ruling: the script's reload sentence is the template's, word for word", () => {
  assert.equal(api.RELOAD, "Reload this page to ask the board again.");
  assert.ok(ACTS_TEMPLATE.includes(api.RELOAD));
  assert.ok(HELD_WORDS.includes(api.RELOAD));
});

test("fix 5/2 ruling, switch on and asking: the held press's 'Reload this page' sentence is hidden; the rest of its words stay", async () => {
  const h = start(harness({ html: HELD_PRESS_PAGE() }));
  const reload = reloadOf(h.doc);
  assert.ok(reload, "the sentence is marked");
  assert.equal(reload.textContent, api.RELOAD);
  assert.equal(reload.hidden, true);
  const words = h.doc.getElementById("acts-t-ACM-1").querySelector(".qa-problem").textContent;
  assert.match(words, /Do not press again:/);
  assert.match(words, /two minutes after the service stopped waiting/);
  hide(h);
  assert.equal(reloadOf(h.doc).hidden, true);
  show(h);
  await h.wait(WATCH_RUN_OUT_MS);
  assert.equal(reloadOf(h.doc).hidden, true);
});

test("fix 5/2 ruling: when the page stops asking (signed out) the reload sentence shows again", async () => {
  const h = start(harness({ html: HELD_PRESS_PAGE() }));
  h.answers.version = () => ({ status: 401, body: JSON.stringify({ signed_in: false }) });
  await h.wait(20000);
  assert.equal(reloadOf(h.doc).hidden, false);
});

test("fix 5/2 ruling: a held block the watch draws again, still held, has its reload sentence hidden too", async () => {
  const h = start(harness({ html: HELD_PRESS_PAGE() }));
  const again = new RegExp('<div class="qa-acts" id="acts-t-ACM-1"[\\s\\S]*?\\n</div>').exec(HELD_PRESS_PAGE())[0];
  h.answers.other = () => ({ status: 200, body: again });
  const old = h.doc.getElementById("acts-t-ACM-1");
  await h.wait(api.HELD_DELAYS_MS[0] + 1000);
  assert.notEqual(h.doc.getElementById("acts-t-ACM-1"), old, "drawn again");
  assert.equal(reloadOf(h.doc).hidden, true);
});

test("fix 5/2 ruling, switch off: the held press's words are untouched", async () => {
  const html = HELD_PRESS_PAGE().replace(/<!-- refresh -->[\s\S]*?<!-- \/refresh -->/, "");
  const h = start(harness({ html }));
  await h.wait(WATCH_RUN_OUT_MS);
  assert.equal(reloadOf(h.doc), null);
  assert.match(h.doc.getElementById("acts-t-ACM-1").querySelector(".qa-problem").textContent, /applying it\.\s+Reload this page to ask the board again\. If the board/);
});

// 1. The said and held lines take no layout height above the content: they sit in a bar fixed to the foot of the window, so nothing he
// is in or reading moves when they appear or go, even at the top of the page where scrolling cannot make up for it. Only the rule's
// presence can be pinned here (the stand-in document lays nothing out); a real browser proves the layout (README).
test("fix 5/1: the said and held lines are in the page's bar, which the page's own rule fixes to the foot of the window, out of the flow", () => {
  const html = FIX("page.html");
  const block = /<!-- refresh -->[\s\S]*?<!-- \/refresh -->/.exec(html)[0];
  const doc = dom.page(html);
  const bar = doc.querySelector("[data-qa-lines]");
  assert.ok(bar, "the bar");
  assert.ok(bar.querySelector("[data-qa-held]") && bar.querySelector("[data-qa-said]"));
  assert.equal(bar.querySelector("[data-qa-heard]"), null);                // the heard line stays under the heading
  assert.match(block, /\[data-qa-lines\]\s*\{[^}]*position:\s*fixed[^}]*bottom:\s*0/);
  assert.match(block, /\[data-qa-lines\]:has\(> p:not\(:empty\)\)\s*\{[^}]*background/);   // readable over what it covers
  assert.doesNotMatch(/\[data-qa-said\][^{]*\{[^}]*display:\s*none/.exec(block) || "", /./);   // the live region is always rendered, so what it says is heard
  // The scroll padding and the board chat's button follow the bar's real height (view.js measures it), at every width.
  assert.match(block, /html\s*\{[^}]*scroll-padding-bottom:\s*calc\(var\(--qa-bar, 0px\)/);
  assert.match(block, /\.qa-chat\s*\{[^}]*bottom:\s*calc\([^}]*var\(--qa-bar, 0px\)/);
  assert.match(block, /main\.qa\s*\{[^}]*padding-bottom:\s*calc\(var\(--qa-bar-room, 0px\)/);
});

// --- The security pass's rulings (after the real-browser pass on fix 5) ---

// 1. The foot bar says its sentence once, is one short line with the one button, and the page's scroll padding follows its real height.
const SHORTEST_HEARD = "Heard from the board less than a minute ago.";

test("ruling 1: the foot bar says what is held back once, in one short sentence with one button, and a screen reader is told once", async () => {
  const h = start(harness());
  type(h.doc, "note-t-ACM-2", "words");
  const writes = watchSaid(h.doc);
  changeTo(h, "fragment_changed.html");
  await h.tick();
  const bar = h.doc.querySelector("[data-qa-lines]");
  const times = () => bar.textContent.split("held back").length - 1;
  assert.equal(times(), 1, bar.textContent);
  assert.equal(bar.querySelectorAll("button").length, 1);
  assert.equal(isMarked(unit(h.doc, "t-ACM-2")), true);
  await h.wait(config(h.doc).said_ms);                                      // the live line is cleared, silently: the held line says it now
  assert.equal(said(h.doc), "");
  assert.equal(heldLine(h.doc), "1 ticket is held back while you are in it.");
  assert.ok(heldLine(h.doc).length <= SHORTEST_HEARD.length);
  assert.equal(times(), 1);
  assert.equal(bar.querySelectorAll("button").length, 1);
  assert.equal(writes.filter(Boolean).length, 1, JSON.stringify(writes));
  await leave(h, "note-t-ACM-2");
  assert.equal(bar.textContent.trim(), "");                                 // released: no words and no button, and nothing said
  assert.equal(bar.querySelectorAll("button").length, 0);
  assert.equal(writes.filter(Boolean).length, 1);
});

for (const last of ["t-ACM-1", "t-ACM-2"]) {
  test("ruling 1: the bar's button draws every section held back, and the focus ends in the box of the one he was in (" + last + ")", async () => {
    const h = start(harness());
    const order = last === "t-ACM-1" ? ["t-ACM-2", "t-ACM-1"] : ["t-ACM-1", "t-ACM-2"];
    order.forEach((key) => type(h.doc, "note-" + key, "typed in " + key));
    changeTo(h, "fragment_back.html");
    await h.wait(20000);
    assert.deepEqual(["t-ACM-1", "t-ACM-2"].map((key) => isMarked(unit(h.doc, key))), [true, true]);
    const button = showButton(h.doc);
    button.focus();                                                         // as a click or the keyboard puts it
    button.click();
    await settle();
    assert.deepEqual(["t-ACM-1", "t-ACM-2"].map((key) => isMarked(unit(h.doc, key))), [false, false]);
    assert.equal(unit(h.doc, "t-ACM-1").getAttribute("class"), "qa-ticket qa-ticket-2");       // drawn
    assert.deepEqual(["t-ACM-1", "t-ACM-2"].map((key) => h.doc.getElementById("note-" + key).value), ["typed in t-ACM-1", "typed in t-ACM-2"]);
    assert.equal(h.doc.activeElement, h.doc.getElementById("note-" + last));
    assert.equal(showButton(h.doc), null);
    assert.equal(h.doc.lost.filter((one) => one !== button).length, 0);       // the button goes after the focus has left it for the box
  });
}

test("ruling 1: the page's rules get the bar's real height, the room under the content never shrinks, and a focused box the bar came over is brought above it", async () => {
  const h = start(harness());
  const box = type(h.doc, "note-t-ACM-2", "words");
  const bar = h.doc.querySelector("[data-qa-lines]");
  // The stand-in's layout: a window 700 high; the bar is 37.4 high with anything in it and has no height empty; the box ends at 690.
  bar.getBoundingClientRect = () => { const tall = bar.textContent.trim() ? 37.4 : 0; return { top: 700 - tall, bottom: 700, height: tall }; };
  box.rect = { top: 600, bottom: 690, height: 90 };
  const root = h.doc.documentElement;
  changeTo(h, "fragment_changed.html");
  await h.tick();
  assert.equal(root.style.getPropertyValue("--qa-bar"), "38px");
  assert.equal(root.style.getPropertyValue("--qa-bar-room"), "38px");
  assert.deepEqual(h.scrolled, [690 - (700 - 37.4) + 8]);                   // the box's foot, 8 above the bar
  await h.wait(config(h.doc).said_ms);                                      // the words change, the height does not: nothing is scrolled again
  assert.equal(h.scrolled.length, 1);
  // The focus moving to something under the bar (a browser brings a text box's caret into view, not the box): scrolled clear too.
  const other = unit(h.doc, "t-ACM-2").querySelector("button");
  other.rect = { top: 640, bottom: 730, height: 90 };
  other.focus();
  assert.deepEqual(h.scrolled.slice(1), [730 - (700 - 37.4) + 8]);
  box.focus();
  h.scrolled.length = 1;
  await leave(h, "note-t-ACM-2");
  assert.equal(root.style.getPropertyValue("--qa-bar"), "0px");
  assert.equal(root.style.getPropertyValue("--qa-bar-room"), "38px");
  assert.equal(h.scrolled.length, 1);
});

test("ruling 1: a focused element that is clear of the bar is not scrolled, and one in the board chat is left alone", async () => {
  for (const where of ["clear", "chat"]) {
    const h = start(harness());
    const box = type(h.doc, "note-t-ACM-2", "words");
    const bar = h.doc.querySelector("[data-qa-lines]");
    bar.getBoundingClientRect = () => { const tall = bar.textContent.trim() ? 37 : 0; return { top: 700 - tall, bottom: 700, height: tall }; };
    box.rect = where === "clear" ? { top: 500, bottom: 600, height: 100 } : { top: 600, bottom: 690, height: 90 };
    if (where === "chat") box.closest("article").setAttribute("data-qa-chat", "");       // stands in for the chat's own fixed panel
    changeTo(h, "fragment_changed.html");
    await h.tick();
    assert.deepEqual(h.scrolled, [], where);
  }
});

// 2. A section's mark is not a line in it: marking and releasing add and remove nothing above (or in) what he is in.
test("ruling 2: marking a section and releasing it put no line in it; a ticket that left says so after its block, not above its summary", async () => {
  const h = start(harness());
  const shape = (key) => unit(h.doc, key).children.map((one) => one.tagName + "." + one.className);
  const before = shape("t-ACM-2");
  type(h.doc, "note-t-ACM-1", "about one");
  type(h.doc, "note-t-ACM-2", "about two");
  changeTo(h, "fragment_changed.html");                                     // ACM-1 left, ACM-2 changed
  await h.wait(20000);
  assert.equal(isMarked(unit(h.doc, "t-ACM-2")), true);
  assert.deepEqual(shape("t-ACM-2"), before);
  const gone = unit(h.doc, "t-ACM-1");
  const note = gone.children[gone.children.length - 1];
  assert.match(note.textContent, /ACM-1 is no longer waiting for you/);
  assert.equal(gone.children.indexOf(note) > gone.children.indexOf(gone.querySelector(".qa-acts")), true);
  assert.equal(gone.children[0].tagName, "H3");
});

// 3. The heard line's words while the page does not ask because it is hidden are short: one line wherever the service's own sentence is one.
test("ruling 3: hidden, and on coming back, the heard line is no longer than the service's shortest heard sentence, and still says it may be old", async () => {
  const h = start(harness({ version: () => new Promise(() => undefined) }));
  hide(h);
  const hidden = h.doc.querySelector("[data-qa-heard]").textContent;
  h.win.fetch = () => new Promise(() => undefined);                         // the answer does not come yet
  show(h);
  const back = h.doc.querySelector("[data-qa-heard]").textContent;
  assert.notEqual(hidden, back);
  for (const words of [hidden, back]) {
    assert.ok(words.length <= SHORTEST_HEARD.length, words);
    assert.match(words, /may be old/);
    assert.doesNotMatch(words, CLAIMS);
  }
});

test("ruling 3: the head's read line, covered while the page does not ask, is no longer than the words it covers", async () => {
  const h = start(harness());
  const before = freshness(h.doc).read;
  assert.equal(before, "Read less than a minute ago.");
  hide(h);
  const covered = freshness(h.doc).read;
  assert.doesNotMatch(covered, CLAIMS);
  assert.match(covered, /may be old/);
  assert.ok(covered.length <= before.length, covered);
});

// 4. Hidden, the page asks nothing at all: an answer that comes back after it was hidden starts no further request.
test("ruling 4: the poll's answer arriving after the tab was hidden asks for nothing more (no board part, no held press); back in front it draws", async () => {
  const h = start(harness());
  changeTo(h, "fragment_changed.html");
  const answer = h.answers.version;
  h.answers.version = (url) => { hide(h); return answer(url); };            // hidden while the ask is out
  await h.tick();
  assert.deepEqual(h.fetched, ["/view/version"]);
  assert.doesNotMatch(unit(h.doc, "t-ACM-2").textContent, /try two, again/);
  await h.wait(600000);
  assert.deepEqual(h.fetched, ["/view/version"]);
  h.answers.version = answer;
  show(h);
  await settle();
  assert.deepEqual(h.fetched.slice(1), ["/view/version", "/view/board?tab=p-p1"]);
  assert.match(unit(h.doc, "t-ACM-2").textContent, /try two, again/);
});

test("ruling 4: the board part arriving after the tab was hidden is not drawn (a draw may ask); back in front it is", async () => {
  const h = start(harness());
  changeTo(h, "fragment_changed.html");
  const board = h.answers.board;
  h.answers.board = (url) => { hide(h); return board(url); };              // hidden while the board part is out
  await h.tick();
  assert.deepEqual(h.fetched, ["/view/version", "/view/board?tab=p-p1"]);
  assert.doesNotMatch(unit(h.doc, "t-ACM-2").textContent, /try two, again/);
  h.answers.board = board;
  show(h);
  await settle();
  assert.match(unit(h.doc, "t-ACM-2").textContent, /try two, again/);
});

test("coming back in front while an ask is still out does not ask a second time", async () => {
  const h = start(harness());
  const real = h.win.fetch;
  const out = [];
  h.win.fetch = (url, init) => new Promise((resolve) => { out.push(() => resolve(real(url, init))); });
  await h.tick();                                                           // the poll's ask goes out and is not answered yet
  hide(h);
  show(h);
  await settle();
  assert.equal(out.length, 1);
  h.win.fetch = real;
  out[0]();
  await settle();
  assert.equal(h.live().length, 1);                                         // answered: the next ask is set, once
});

// 5. Focus on the summary of a closed opener releases a section that goes, as it does one that is drawn again; the focus is handed on.
async function goneWithSummaryFocus(h, key) {
  const box = h.doc.getElementById("note-" + key);
  box.value = "";
  const summary = unit(h.doc, key).querySelector("summary");
  summary.focus();                                                          // from the box to the closed opener's summary
  await h.wait(0);
}

test("ruling 5: a ticket that left is released by focus on its closed opener's summary; the focus goes to the next ticket's title link", async () => {
  const h = start(harness());
  type(h.doc, "note-t-ACM-1", "about the footer");
  changeTo(h, "fragment_changed.html");                                     // ACM-1 left
  await h.tick();
  assert.ok(unit(h.doc, "t-ACM-1"));
  await goneWithSummaryFocus(h, "t-ACM-1");
  assert.equal(unit(h.doc, "t-ACM-1"), null);
  const next = unit(h.doc, units(h.doc, "p-p1")[0]).querySelector("h3 a");
  assert.equal(h.doc.activeElement, next);
  assert.equal(h.doc.lost.length, 0);
});

test("ruling 5: the last ticket of its tab, released the same way: the focus goes to the tab the page then shows, never to the page itself", async () => {
  const h = start(harness());
  type(h.doc, "note-t-ACM-2", "still writing");
  changeTo(h, "fragment_no_app.html");                                      // the App tab's tickets all left
  await h.tick();
  assert.ok(unit(h.doc, "t-ACM-2"));
  await goneWithSummaryFocus(h, "t-ACM-2");
  assert.equal(unit(h.doc, "t-ACM-2"), null);
  assert.equal(h.doc.querySelector('[data-qa-panel="p-p1"]'), null);
  const shown = h.doc.querySelector('a[data-qa-tab][aria-current="page"]');
  assert.notEqual(shown.getAttribute("data-qa-tab"), "p-p1");
  assert.equal(h.doc.activeElement, shown);
  assert.notEqual(h.doc.activeElement, h.doc.body);
});

test("ruling 5: focus in an open opener, or text in the box, still keeps a ticket that left", async () => {
  for (const how of ["open", "text"]) {
    const h = start(harness());
    const box = type(h.doc, "note-t-ACM-1", "about the footer");
    changeTo(h, "fragment_changed.html");
    await h.tick();
    const opener = unit(h.doc, "t-ACM-1").querySelector("details");
    if (how === "open") { box.value = ""; opener.open = true; }
    opener.querySelector("summary").focus();
    await h.wait(0);
    assert.ok(unit(h.doc, "t-ACM-1"), how);
    assert.equal(h.doc.activeElement, opener.querySelector("summary"), how);
  }
});

// A ticket that moved to another tab while he was in it stays where he is; once he has left it, the next ask puts it in its own tab.
test("a ticket that moved tabs while he was typing in it is said to be held back, and is in its own tab at the next ask after he leaves it", async () => {
  const h = start(harness());
  const page = FIX("fragment_same.html");
  const article = /<article class="qa-ticket qa-ticket-2" data-qa-unit="t-ACM-2"[\s\S]*?<\/article>/.exec(page)[0];
  const moved = page.replace(article, "").replace(/(<div class="qa-panel"[^>]*data-qa-panel="planning"[^>]*>)/, "$1" + article)
    .replace(/data-qa-version="[^"]+"/, 'data-qa-version="moved"');
  const box = type(h.doc, "note-t-ACM-2", "words");
  h.answers.version = () => ({ status: 200, body: JSON.stringify({ version: "moved", ages: Number(current(h.doc).ages), heard: "", board_ok: true, signed_in: true }) });
  h.answers.board = () => ({ status: 200, body: moved });
  await h.wait(20000);
  assert.deepEqual(units(h.doc, "p-p1"), ["t-ACM-1", "t-ACM-2"]);            // where he is
  assert.equal(isMarked(unit(h.doc, "t-ACM-2")), true);
  assert.match(said(h.doc), /1 ticket is held back while you are in it/);
  box.value = "";
  box.blur();
  await h.wait(20000);                                                      // he left it; the version has not moved since
  assert.deepEqual(units(h.doc, "p-p1"), ["t-ACM-1"]);
  assert.equal(units(h.doc, "planning").includes("t-ACM-2"), true);
  assert.equal(h.doc.querySelector("[data-qa-lines]").textContent.trim(), "");
});

// --- Signed out (the switch on): whichever of the page's asks learns it first, every one of them stops at once, in one voice ---

// What a signed-out /section gives a fetch: the redirect followed to the sign-in page.
const SIGN_IN_PAGE = { status: 200, redirected: true, url: "https://qa.alpha.example.test/signin", body: "<!doctype html><title>Sign in</title><form action='/signin'></form>" };
const SIGNED_OUT_401 = { status: 401, body: JSON.stringify({ signed_in: false }) };
const PENDING_PAGE = () => FIX("page.html").replace('<div class="qa-acts" id="acts-t-ACM-1" tabindex="-1"', '<div class="qa-acts" id="acts-t-ACM-1" tabindex="-1" data-qa-pending="1"');
const sectionAsks = (h) => h.fetched.filter((url) => url.startsWith("/section")).length;
const polls = (h) => h.fetched.filter((url) => url.startsWith("/view/")).length;

test("signed out, the poll learns it: the held watch stops at once, the held press says to reload, and nothing claims asking", async () => {
  const h = start(harness({ html: HELD_PRESS_PAGE() }));
  await h.wait(api.HELD_DELAYS_MS[0]);
  assert.equal(heldAsks(h), 1);
  assert.equal(watchLineOf(h.doc, "t-ACM-1"), api.WATCHING);
  assert.equal(reloadOf(h.doc).hidden, true);
  h.answers.version = () => SIGNED_OUT_401;
  await h.wait(20000);                                                      // the poll's next ask
  const asked = h.fetched.length;
  assert.match(said(h.doc), /You have been signed out/);
  assert.equal(watchLineOf(h.doc, "t-ACM-1"), api.STOPPED);
  assert.equal(reloadOf(h.doc).hidden, false);                              // the template's own sentence, shown again
  assert.doesNotMatch(h.doc.body.textContent, ASKING_CLAIM);
  await h.wait(600000);
  assert.equal(h.fetched.length, asked);                                    // no request of any kind
  assert.equal(h.live().filter((one) => one.ms > 0 && one.fn.name !== "clear").length, 0);
  assert.equal(watchLineOf(h.doc, "t-ACM-1"), api.STOPPED);
});

for (const [kind, page] of [["held", HELD_PRESS_PAGE], ["pending", PENDING_PAGE]]) {
  test("signed out, the " + kind + " watch learns it first (its answer is the sign-in page): the page says so once and everything stops", async () => {
    const h = start(harness({ html: page() }));
    h.answers.other = () => SIGN_IN_PAGE;
    const writes = watchSaid(h.doc);
    await h.wait(kind === "held" ? api.HELD_DELAYS_MS[0] : 4000);           // the watch's first ask, before the poll's
    assert.equal(sectionAsks(h), 1);
    assert.equal(polls(h), 0);
    assert.match(said(h.doc), /You have been signed out/);
    assert.match(h.doc.querySelector("[data-qa-heard]").textContent, /stopped looking for changes when you were signed out/);
    if (kind === "held") assert.equal(watchLineOf(h.doc, "t-ACM-1"), api.STOPPED);
    assert.doesNotMatch(h.doc.body.textContent, ASKING_CLAIM);
    await h.wait(600000);
    assert.equal(sectionAsks(h), 1);
    assert.equal(polls(h), 0);
    assert.equal(writes.filter((one) => /signed out/.test(one)).length, 1);
  });
}

test("signed out, a 401 to a watch's ask stops everything the same way", async () => {
  const h = start(harness({ html: HELD_PRESS_PAGE() }));
  h.answers.other = () => SIGNED_OUT_401;
  await h.wait(600000);
  assert.equal(sectionAsks(h), 1);
  assert.equal(polls(h), 0);
  assert.equal(watchLineOf(h.doc, "t-ACM-1"), api.STOPPED);
});

// The switch off (the live page): a watch whose own answer is the sign-in page stops at once too; nothing else of W-H4's watch changes.
const OFF = (html) => html.replace(/<!-- refresh -->[\s\S]*?<!-- \/refresh -->/, "");

for (const [kind, page, first] of [["held", HELD_PRESS_PAGE, api.HELD_DELAYS_MS[0]], ["pending", PENDING_PAGE, 4000]]) {
  test("switch off, signed out: the " + kind + " watch stops at its first answer that is the sign-in page, and a held press says to reload", async () => {
    const h = start(harness({ html: OFF(page()) }));
    h.answers.other = () => SIGN_IN_PAGE;
    await h.wait(first);
    assert.equal(sectionAsks(h), 1);
    if (kind === "held") {
      assert.equal(watchLineOf(h.doc, "t-ACM-1"), api.STOPPED);
      assert.equal(reloadOf(h.doc), null);                                  // the template's own sentence, never hidden with the switch off
      assert.match(h.doc.getElementById("acts-t-ACM-1").textContent, /Reload this page to ask the board again\./);
    }
    assert.doesNotMatch(h.doc.body.textContent, ASKING_CLAIM);
    await h.wait(600000);
    assert.equal(sectionAsks(h), 1);
    assert.equal(h.fetched.length, 1);                                      // and with the switch off nothing else of the page asks
    assert.equal(h.live().length, 0);
  });
}

test("switch off: answers that are not the sign-in page (nothing new yet, an error) leave the held watch on its schedule, as before", async () => {
  for (const answer of [{ status: 200, body: "" }, { status: 502, body: "" }]) {
    const h = start(harness({ html: OFF(HELD_PRESS_PAGE()) }));
    h.answers.other = () => answer;
    await h.wait(api.HELD_DELAYS_MS[0] + 3 * api.HELD_DELAYS_MS[1]);
    assert.equal(sectionAsks(h), 4);
    assert.equal(watchLineOf(h.doc, "t-ACM-1"), api.WATCHING);
  }
});

// --- W-J9: a press on its way says so ---

const OFF_PAGE = () => FIX("page.html").replace(/<!-- refresh -->[\s\S]*?<!-- \/refresh -->/, "");
// A post that is answered only when the test says: `answer(body)`, `answer("throw")` or `answer({status, body})`.
function onItsWay(h) {
  let answer;
  const posted = [];
  h.answers.post = (url, init) => { posted.push([url, init.body]); return new Promise((resolve) => { answer = (late) => resolve(typeof late === "string" && late !== "throw" ? { status: 200, body: late } : late); }); };
  return { posted, answer: async (late) => { answer(late); await settle(); } };
}
function press(h, key, label) {
  const button = h.doc.getElementById("acts-" + key).querySelectorAll("button").filter((one) => one.textContent.trim() === label)[0];
  assert.ok(button, label);
  h.doc.dispatchEvent({ type: "submit", target: button.closest("form"), submitter: button });
  return button;
}
function sending(doc) { return doc.querySelectorAll("[data-qa-sending]"); }
const WAY = (label) => "“" + label + "” is on its way to this service. This section will show what it did when the service answers.";

test("W-J9, switch off: from the press until the answer the pressed button is disabled and a line beside it says it is on its way, politely, once", async () => {
  const h = start(harness({ html: OFF_PAGE() }));
  const post = onItsWay(h);
  const button = press(h, "t-ACM-1", "QA complete");
  await settle();
  assert.equal(button.disabled, true);
  const line = sending(h.doc)[0];
  assert.ok(line, "a line says it is on its way");
  assert.equal(line.getAttribute("role"), "status");                    // the section's one voice, with no foot bar on the page
  assert.ok(line.closest("form") === button.closest("form"));
  assert.equal(line.parentNode, button.parentNode.parentNode);           // right after the row of buttons
  assert.equal(line.textContent, "");                                    // a live line that arrives with its words is often not read
  await h.wait(0);                                                       // the words go into the live line a moment after it is in the page
  assert.equal(line.textContent, WAY("QA complete"));
  assert.equal(sending(h.doc).length, 1);
  await post.answer(actsAnswer("page.html", "t-ACM-1", "Pressed QA complete."));
  assert.equal(sending(h.doc).length, 0);
  assert.match(h.doc.getElementById("acts-t-ACM-1").textContent, /Pressed QA complete\./);
  assert.ok(h.doc.activeElement.matches(".qa-result"));
  assert.equal(post.posted.length, 1);
});

test("W-J9: every press and every save that posts by script says it, with its own button's name", async () => {
  const labels = [["t-ACM-1", "Save note"], ["t-ACM-1", "QA complete"], ["t-ACM-2", "Accept"]];
  for (const [key, label] of labels) {
    for (const html of [OFF_PAGE(), FIX("page.html")]) {
      const h = start(harness({ html }));
      onItsWay(h);
      press(h, key, label);
      await h.wait(0);
      assert.equal(sending(h.doc)[0].textContent, WAY(label), label);
    }
  }
  // Start, Finish this press, Notify the team and Send to team are buttons of the same forms, posted the same way.
  for (const label of ["Start", "Finish this press", "Notify the team (2)", "Send to team"]) {
    const h = start(harness({ html: OFF_PAGE().replace(">QA complete</button>", ">" + label + "</button>") }));
    onItsWay(h);
    press(h, "t-ACM-1", label);
    await h.wait(0);
    assert.equal(sending(h.doc)[0].textContent, WAY(label), label);
  }
});

test("W-J9, switch on: the foot bar's live line says it once, the line in the section is not a second voice, and the answer clears both", async () => {
  const h = start(harness());
  const writes = watchSaid(h.doc);
  const post = onItsWay(h);
  press(h, "t-ACM-1", "QA complete");
  await settle();
  assert.deepEqual(writes, [WAY("QA complete")]);
  assert.equal(sending(h.doc)[0].textContent, WAY("QA complete"));
  assert.equal(sending(h.doc)[0].getAttribute("role"), null);
  await h.tick();                                                        // a poll while it is on its way says nothing of it again
  await h.tick();
  assert.equal(writes.filter((one) => one === WAY("QA complete")).length, 1);
  await post.answer(actsAnswer("page.html", "t-ACM-1", "Pressed QA complete."));
  assert.equal(said(h.doc), "");                                         // the bar no longer says it is on its way
  assert.equal(sending(h.doc).length, 0);
});

test("W-J9: a request that fails gives the button back with the words that it may or may not have gone, keeps the text, and sends nothing again", async () => {
  for (const [how, failure, words] of [["lost", "throw", /No answer came back/], ["front", { status: 502, body: "Bad Gateway" }, /No answer came back/],
                                       ["timeout", { status: 504, body: "" }, /No answer came back/],
                                       ["error", { status: 500, body: "<p>Something went wrong.</p>" }, /answered with an error/]]) {
    for (const html of [OFF_PAGE(), FIX("page.html")]) {
      const h = start(harness({ html }));
      const post = onItsWay(h);
      const box = type(h.doc, "note-t-ACM-1", "my words");
      const button = h.doc.getElementById("acts-t-ACM-1").querySelectorAll("button").filter((one) => one.textContent.trim() === "QA complete")[0];
      button.focus();                                                    // a click puts the focus on the button,
      press(h, "t-ACM-1", "QA complete");
      button.blur();                                                     // and the browser drops it when the button is turned off
      assert.equal(h.doc.activeElement, h.doc.body);
      await post.answer(failure);
      assert.equal(button.disabled, false, how);
      assert.equal(sending(h.doc).length, 0, how);
      const note = h.doc.getElementById("acts-t-ACM-1").querySelector('[role="alert"]');
      assert.match(note.textContent, words, how);
      assert.match(note.textContent, /not known whether it was sent/, how);
      assert.equal(box.value, "my words", how);
      assert.equal(h.doc.activeElement, button, how);                    // back where he was, the button enabled
      if (html !== OFF_PAGE()) assert.equal(said(h.doc), "", how);
      await h.wait(120000);
      assert.equal(post.posted.length, 1, how);
    }
  }
});

test("W-J9, switch on: a section whose press is on its way is not drawn under it, nor said to be held back; it is drawn when the answer comes", async () => {
  const h = start(harness());
  const post = onItsWay(h);
  const held = unit(h.doc, "t-ACM-1");
  press(h, "t-ACM-1", "QA complete");
  changeTo(h, "fragment_back.html");
  await h.tick();
  assert.equal(unit(h.doc, "t-ACM-1"), held);
  assert.equal(held.getAttribute("class"), "qa-ticket qa-ticket-1");
  assert.equal(isMarked(held), false);                                   // the bar does not call it held back while it is on its way
  assert.equal(showButton(h.doc), null);
  assert.equal(h.doc.querySelector("[data-qa-held]").textContent, "");
  await post.answer(actsAnswer("page.html", "t-ACM-1", "Pressed QA complete."));
  await h.wait(0);
  assert.equal(unit(h.doc, "t-ACM-1").getAttribute("class"), "qa-ticket qa-ticket-2");     // the newer head, around the answer's block
  assert.match(unit(h.doc, "t-ACM-1").textContent, /Pressed QA complete\./);
  assert.equal(isMarked(unit(h.doc, "t-ACM-1")), false);
});

test("W-J9, switch on: a section held back before the press is not drawn under the press by Show the newer state; a failure with text in the box holds it back again", async () => {
  const h = start(harness());
  type(h.doc, "note-t-ACM-1", "half a thought");
  changeTo(h, "fragment_back.html");
  await h.tick();
  assert.ok(isMarked(unit(h.doc, "t-ACM-1")));
  const post = onItsWay(h);
  const form = press(h, "t-ACM-1", "QA complete").closest("form");
  await settle();
  assert.equal(isMarked(unit(h.doc, "t-ACM-1")), false);
  assert.equal(showButton(h.doc), null);
  assert.ok(h.doc.contains(form));
  await post.answer("throw");
  await h.wait(0);
  assert.ok(h.doc.contains(form), "the section is the one he pressed in");
  assert.equal(h.doc.getElementById("note-t-ACM-1").value, "half a thought");
  assert.ok(isMarked(unit(h.doc, "t-ACM-1")));
  assert.ok(showButton(h.doc));
});

const RERUN = '<div class="qa-rerun" id="harness-App"><form method="post" action="/harness/again"><input type="hidden" name="csrf_token" value="CSRF">'
  + '<input type="hidden" name="app" value="App"><button class="qa-btn" type="submit">Run it again</button></form></div>';

test("W-J9: Run it again, a form post the browser follows, says it is on its way and is not sent twice; back to the page from the next, it is as before", async () => {
  for (const html of [OFF_PAGE(), FIX("page.html")]) {
    const h = start(harness({ html: html.replace("</main>", RERUN + "</main>") }));
    const form = h.doc.querySelector(".qa-rerun form");
    const button = form.querySelector("button");
    const first = { type: "submit", target: form, submitter: button };
    h.doc.dispatchEvent(first);
    assert.equal(first.defaultPrevented, false);                         // the browser posts it, as without script
    await h.wait(0);
    assert.equal(button.disabled, true);
    assert.equal(sending(h.doc)[0].textContent, "“Run it again” is on its way to this service. This section will show what it did when the service answers.");
    const second = { type: "submit", target: form, submitter: button };
    h.doc.dispatchEvent(second);
    assert.equal(second.defaultPrevented, true);                         // one press, one request
    (h.listeners.pageshow || []).forEach((fn) => fn({ type: "pageshow", persisted: true }));
    assert.equal(button.disabled, false);
    assert.equal(sending(h.doc).length, 0);
    const again = { type: "submit", target: form, submitter: button };
    h.doc.dispatchEvent(again);
    assert.equal(again.defaultPrevented, false);
  }
});

test("W-J9 refactor: Run it again is never left dead: the button is back when no page has come, and when the page is shown again with it restored off", async () => {
  const h = start(harness({ html: OFF_PAGE().replace("</main>", RERUN + "</main>") }));
  const form = h.doc.querySelector(".qa-rerun form");
  const button = form.querySelector("button");
  h.doc.dispatchEvent({ type: "submit", target: form, submitter: button });
  await h.wait(29000);
  assert.equal(button.disabled, true);                                   // still on its way
  assert.equal(sending(h.doc).length, 1);
  await h.wait(2000);                                                    // he stopped the load, or the answer was no page: the page is still here
  assert.equal(button.disabled, false);
  assert.equal(sending(h.doc).length, 0);
  assert.notEqual(h.doc.activeElement, button);                          // nothing failed that he knows of: the focus is not moved
  const again = { type: "submit", target: form, submitter: button };
  h.doc.dispatchEvent(again);
  assert.equal(again.defaultPrevented, false);                           // and it can be pressed
  // A page the browser brings back from its history with the button restored off (no script state kept): it is turned on.
  const back = start(harness({ html: OFF_PAGE().replace("</main>", RERUN + "</main>") }));
  const restored = back.doc.querySelector(".qa-rerun form button");
  restored.disabled = true;
  (back.listeners.pageshow || []).forEach((fn) => fn({ type: "pageshow", persisted: false }));
  assert.equal(restored.disabled, false);
});

test("W-J9 refactor: the pressed button's name is said as it is written, whatever it holds", async () => {
  const label = "Notify $& the $' team $1 ($`)";
  const h = start(harness({ html: OFF_PAGE().replace(">QA complete</button>", () => ">" + label + "</button>") }));
  onItsWay(h);
  press(h, "t-ACM-1", label);
  await h.wait(0);
  assert.equal(sending(h.doc)[0].textContent, WAY(label));
  assert.equal(sending(h.doc)[0].children.length, 0);                    // text, never markup
});

// A draft's own form, as _acts.html draws it above the section's main form.
const DRAFT_FORM = '<form class="qa-form" method="post" action="/note" data-qa-inplace="1"><input type="hidden" name="note_id" value="7">'
  + '<textarea id="edit-t-ACM-1-7" name="note">a draft</textarea><div class="qa-buttons"><button class="qa-btn" type="submit" name="do" value="update">Save the change</button>'
  + '<button class="qa-btn" type="submit" name="do" value="delete">Delete this draft</button></div></form>';
const WITH_DRAFT = (html) => html.replace(/(id="acts-t-ACM-1"[^>]*>)/, "$1" + DRAFT_FORM);

test("W-J9 refactor: while a press or a send of a section is on its way, the buttons of its other forms are off too, and all are back after a failure", async () => {
  for (const html of [WITH_DRAFT(OFF_PAGE()), WITH_DRAFT(FIX("page.html"))]) {
    const h = start(harness({ html }));
    const post = onItsWay(h);
    const acts = h.doc.getElementById("acts-t-ACM-1");
    const other = h.doc.getElementById("acts-t-ACM-2").querySelectorAll("button");
    press(h, "t-ACM-1", "QA complete");
    await settle();
    assert.deepEqual(acts.querySelectorAll("button").map((one) => one.disabled), [true, true, true, true]);   // the draft's two, Save note, QA complete
    assert.ok(other.every((one) => !one.disabled));                      // another ticket's are his to press
    assert.equal(sending(h.doc).length, 1);                              // one line, by the pressed button
    await post.answer("throw");
    assert.ok(acts.querySelectorAll("button").every((one) => !one.disabled));
  }
});

test("W-J9 refactor: a press that fails again says so once: the sentence of the earlier failure goes", async () => {
  const h = start(harness({ html: OFF_PAGE() }));
  const post = onItsWay(h);
  press(h, "t-ACM-1", "QA complete");
  await post.answer({ status: 403, body: "" });
  press(h, "t-ACM-1", "QA complete");
  await post.answer("throw");
  const notes = h.doc.getElementById("acts-t-ACM-1").querySelectorAll('[role="alert"]');
  assert.equal(notes.length, 1);
  assert.match(notes[0].textContent, /No answer came back/);
  assert.equal(post.posted.length, 2);
});

test("W-J9 refactor: a failure does not take the focus from where he has gone meanwhile", async () => {
  const h = start(harness({ html: OFF_PAGE() }));
  const post = onItsWay(h);
  press(h, "t-ACM-1", "QA complete");
  const elsewhere = type(h.doc, "note-t-ACM-2", "the next ticket");
  await post.answer("throw");
  assert.equal(h.doc.activeElement, elsewhere);
  assert.equal(elsewhere.value, "the next ticket");
});

test("W-J9 refactor, switch on: what a poll said while a press was on its way is not cut short by the answer", async () => {
  const h = start(harness());
  const post = onItsWay(h);
  press(h, "t-ACM-1", "QA complete");
  changeTo(h, "fragment_changed.html");                                  // ACM-2 changed and ACM-3 arrived; ACM-1 has left the list
  await h.tick();
  const told = said(h.doc);
  assert.match(told, /arrived/);
  await post.answer(actsAnswer("page.html", "t-ACM-1", "Pressed QA complete."));
  assert.equal(said(h.doc), told);                                       // the answer clears only its own sentence
});

test("W-J9 refactor, switch on: the focus leaving a section whose press is on its way does not call it held back", async () => {
  const h = start(harness());
  onItsWay(h);
  const box = type(h.doc, "note-t-ACM-1", "");
  press(h, "t-ACM-1", "QA complete");
  changeTo(h, "fragment_back.html");                                     // a newer state of ACM-1 is kept for when the press answers
  await h.tick();
  box.blur();                                                            // what was kept is looked at when the focus leaves a section
  await h.wait(0);
  assert.equal(isMarked(unit(h.doc, "t-ACM-1")), false);
  assert.equal(showButton(h.doc), null);
  assert.equal(sending(h.doc).length, 1);
});

test("W-J9 refactor, switch on: a ticket that moved tabs while its press is on its way is not drawn under the press by Show the newer state", async () => {
  const h = start(harness());
  const page = FIX("fragment_same.html");
  const article = /<article class="qa-ticket qa-ticket-2" data-qa-unit="t-ACM-2"[\s\S]*?<\/article>/.exec(page)[0];
  const moved = page.replace(article, "").replace(/(<div class="qa-panel"[^>]*data-qa-panel="planning"[^>]*>)/, "$1" + article)
    .replace(/data-qa-version="[^"]+"/, 'data-qa-version="moved"');
  const post = onItsWay(h);
  const form = press(h, "t-ACM-2", "Accept").closest("form");
  h.answers.version = () => ({ status: 200, body: JSON.stringify({ version: "moved", ages: Number(current(h.doc).ages), heard: "", board_ok: true, signed_in: true }) });
  h.answers.board = () => ({ status: 200, body: moved });
  await h.tick();
  assert.deepEqual(units(h.doc, "p-p1"), ["t-ACM-1", "t-ACM-2"]);        // where he pressed
  if (showButton(h.doc)) { showButton(h.doc).click(); await settle(); }
  assert.ok(h.doc.contains(form), "the form he pressed is still the one in the page");
  assert.equal(sending(h.doc).length, 1);
  await post.answer(actsAnswer("page.html", "t-ACM-2", "Pressed Accept."));
  assert.equal(sending(h.doc).length, 0);
});

test("W-J9, switch on but the page no longer asking (signed out, the switch turned off): a press leaves the foot bar's lasting sentence as it is", async () => {
  for (const [status, words] of [[401, /signed out/], [404, /no longer looks for changes/]]) {
    const h = start(harness());
    h.answers.version = () => ({ status, body: status === 401 ? JSON.stringify({ signed_in: false }) : "<!doctype html>" });
    await h.tick();
    const before = h.doc.querySelector("[data-qa-said]").outerHTML;
    assert.match(said(h.doc), words);
    const post = onItsWay(h);
    press(h, "t-ACM-1", "Save note");
    await h.wait(0);
    assert.equal(h.doc.querySelector("[data-qa-said]").outerHTML, before, String(status));      // the bar is not used: it says what stays true
    const line = sending(h.doc)[0];
    assert.equal(line.getAttribute("role"), "status", String(status));                           // the section's own line is the voice
    assert.equal(line.textContent, WAY("Save note"));
    await post.answer(actsAnswer("page.html", "t-ACM-1", "Note saved."));
    assert.equal(h.doc.querySelector("[data-qa-said]").outerHTML, before, String(status));
  }
});

test("W-J5 fix-1, lanes off: the focus moving to Show the newer state releases a unit held only by focus, as before", async () => {
  const h = start(harness());
  unit(h.doc, "t-ACM-1").querySelector("h3 a").focus();
  changeTo(h, "fragment_back.html");
  await h.tick();
  assert.ok(isMarked(unit(h.doc, "t-ACM-1")));
  showButton(h.doc).focus();
  for (const one of h.live().filter((t) => t.ms === 0)) { one.ran = true; one.fn(); }
  await settle();
  assert.equal(unit(h.doc, "t-ACM-1").getAttribute("class"), "qa-ticket qa-ticket-2");
  assert.equal(isMarked(unit(h.doc, "t-ACM-1")), false);
});
