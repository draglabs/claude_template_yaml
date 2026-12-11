/* W-H11: the Archive. The real view.js, run against the service's own pages and fragments (tests/js/fixtures/archive_*, drawn by the
   service: test_archive_fixtures.py checks they still are) in a stand-in document (mini_dom.js). The stand-in has no layout: an
   IntersectionObserver is a fake the test fires by hand, which is what cannot be shown here without a real browser. */
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const dom = require("./mini_dom.js");
const api = require("../../qa/static/view.js");

const FIX = (name) => fs.readFileSync(path.join(__dirname, "fixtures", name), "utf8");
const settle = async () => { for (let i = 0; i < 20; i += 1) await new Promise((resolve) => setImmediate(resolve)); };

class FakeObserver {
  constructor(callback) { this.callback = callback; this.watched = new Set(); this.observed = 0; FakeObserver.last = this; }
  observe(el) { this.watched.add(el); this.observed += 1; if (FakeObserver.onObserve) FakeObserver.onObserve(this, el); }
  unobserve(el) { this.watched.delete(el); }
  // The end of the list comes into view (or is still in view when it is watched afresh).
  reach(el, visible = true) { if (this.watched.has(el)) this.callback([{ target: el, isIntersecting: visible }]); }
}

function harness(options = {}) {
  FakeObserver.onObserve = null;
  const doc = dom.page(options.html || FIX("archive_page.html"));
  const fetched = [];
  const replaced = [];
  const timers = [];
  const routes = Object.assign({
    "/archive/items?tab=p-p1&after=a-ACM-116&count=10": () => FIX("archive_more_1.html"),
    "/archive/items?tab=p-p1&after=a-ACM-106&count=20": () => FIX("archive_more_2.html"),
    "/archive/items?tab=p-p1": () => FIX("archive_section.html"),
  }, options.routes || {});
  const pending = [];
  const win = {
    location: { search: "?tab=p-p1&sub=archive" }, history: { replaceState: (s, t, url) => replaced.push(url) }, DOMParser: dom.DOMParser,
    setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; },
    clearTimeout: () => undefined,
    fetch: (url) => {
      fetched.push(url);
      const answer = routes[url];
      const reply = () => (answer ? Promise.resolve({ ok: true, status: 200, text: () => Promise.resolve(answer()) })
        : Promise.resolve({ ok: false, status: 404, text: () => Promise.resolve("") }));
      if (options.hold) return new Promise((resolve) => pending.push(() => resolve(reply())));
      return reply();
    },
  };
  const archive = api.startArchive(win, doc, { IntersectionObserver: FakeObserver });
  const runTimers = async () => { while (timers.length) { timers.shift().fn(); await settle(); } };
  const release = async () => { while (pending.length) { pending.shift()(); await settle(); } };
  const foot = () => doc.querySelector("[data-qa-archive] [data-qa-archive-foot]");
  const keys = () => doc.querySelectorAll("[data-qa-archive-list] [data-qa-archived]").map((one) => one.getAttribute("data-qa-archived"));
  return { doc, win, archive, fetched, replaced, timers, runTimers, release, foot, keys, observer: FakeObserver.last };
}

const more = (url) => url.startsWith("/archive/items") && url.includes("after=");

test("reaching the end loads the next ten once, after the last, and keeps the link the focus is on", async () => {
  const h = harness();
  assert.deepEqual(h.keys().length, 10);
  const link = h.foot().querySelector("a[data-qa-archive-more]");
  link.focus();
  h.observer.reach(h.foot());
  await settle();
  assert.equal(h.fetched.filter(more).length, 1);
  assert.deepEqual(h.keys().slice(8, 12), ["a-ACM-117", "a-ACM-116", "a-ACM-115", "a-ACM-114"]);
  assert.equal(h.keys().length, 20);
  assert.equal(h.doc.activeElement, link);                                   // the same link, still focused, now pointing further on
  assert.equal(link.getAttribute("href"), "/?tab=p-p1&sub=archive&shown=30#a-ACM-105");
  assert.equal(h.foot().getAttribute("data-qa-archive-after"), "a-ACM-106");
});

test("two reaches at once, or one while a load is in flight, make one load", async () => {
  const h = harness({ hold: true });
  h.observer.reach(h.foot());
  h.observer.reach(h.foot());
  await settle();
  h.observer.reach(h.foot());                                                 // in flight: ignored
  assert.equal(h.fetched.filter(more).length, 1);
  await h.release();
  assert.equal(h.keys().length, 20);
  assert.equal(h.fetched.filter(more).length, 1);
});

test("the end watched afresh loads again only while it is still in view, and the end of the list stops it", async () => {
  const h = harness();
  h.observer.reach(h.foot());
  await settle();
  assert.equal(h.fetched.filter(more).length, 1);
  await h.runTimers();                                                        // laid out: watched afresh, and now out of view
  h.observer.reach(h.foot(), false);
  await settle();
  assert.equal(h.fetched.filter(more).length, 1);
  FakeObserver.onObserve = (observer, el) => observer.reach(el);              // from here, still in view when watched afresh
  h.observer.reach(h.foot());
  await settle();
  await h.runTimers();
  await settle();
  assert.equal(h.fetched.filter(more).length, 2);
  assert.equal(h.keys().length, 25);
  assert.equal(h.foot().querySelector("a[data-qa-archive-more]"), null);
  assert.match(h.foot().textContent, /That is the end of the Archive: 25 closed tickets\./);
  await h.runTimers();
  h.observer.reach(h.foot());
  await settle();
  assert.equal(h.fetched.filter(more).length, 2);                             // nothing more is asked for
});

test("what is typed in an archived ticket's box, and where the focus is, survive ten more arriving", async () => {
  const h = harness();
  const box = h.doc.getElementById("note-a-ACM-120");
  box.value = "half a note";
  box.focus();
  h.observer.reach(h.foot());
  await settle();
  assert.equal(h.keys().length, 20);
  assert.equal(h.doc.getElementById("note-a-ACM-120"), box);
  assert.equal(box.value, "half a note");
  assert.equal(h.doc.activeElement, box);
});

test("Show 10 more pressed with the keyboard loads in place, and at the end the focus goes to the sentence that says so", async () => {
  const h = harness();
  h.foot().querySelector("a[data-qa-archive-more]").click();
  await settle();
  assert.equal(h.keys().length, 20);
  const link = h.foot().querySelector("a[data-qa-archive-more]");
  link.focus();
  link.click();
  await settle();
  assert.equal(h.keys().length, 25);
  assert.equal(h.doc.activeElement, h.foot());
});

test("a load that fails says so at the end and asks nothing by itself", async () => {
  const h = harness({ routes: { "/archive/items?tab=p-p1&after=a-ACM-116&count=10": undefined } });
  h.observer.reach(h.foot());
  await settle();
  await h.runTimers();
  assert.equal(h.fetched.filter(more).length, 1);
  assert.match(h.foot().textContent, /could not be loaded just now/);
  assert.ok(h.foot().querySelector("a[data-qa-archive-more]"));
});

test("the sub-tabs switch in place: the waiting tickets stay in the page with what was typed, and the address says which", async () => {
  const h = harness({ html: FIX("archive_waiting_page.html") });
  const box = h.doc.getElementById("note-t-ACM-1");
  box.value = "typed while waiting";
  const archiveLink = h.doc.querySelector("a[data-qa-sub=archive]");
  archiveLink.click();
  await settle();
  assert.ok(h.doc.querySelector("[data-qa-waiting]").hasAttribute("hidden"));
  assert.deepEqual(h.fetched, ["/archive/items?tab=p-p1"]);
  assert.equal(h.keys().length, 10);
  assert.equal(archiveLink.getAttribute("aria-current"), "page");
  assert.deepEqual(h.replaced, ["/?tab=p-p1&sub=archive"]);
  assert.equal(h.doc.querySelector("a[data-qa-tab=planning]").getAttribute("href"), "/?tab=planning&sub=archive");
  const waitingLink = h.doc.querySelector("a[data-qa-sub=waiting]");
  waitingLink.click();
  await settle();
  assert.ok(!h.doc.querySelector("[data-qa-waiting]").hasAttribute("hidden"));
  assert.ok(h.doc.querySelector("[data-qa-archive]").hasAttribute("hidden"));
  assert.equal(h.doc.getElementById("note-t-ACM-1").value, "typed while waiting");
  assert.equal(h.doc.querySelector("a[data-qa-tab=planning]").getAttribute("href"), "/?tab=planning");
  assert.deepEqual(h.replaced, ["/?tab=p-p1&sub=archive", "/?tab=p-p1"]);
  archiveLink.click();
  await settle();
  assert.deepEqual(h.fetched, ["/archive/items?tab=p-p1"]);                   // fetched once: shown again from the page
});

test("a rundown is fetched when its opener is opened, asked again while it is being read, then drawn", async () => {
  let read = false;
  const h = harness({ routes: { "/archive/rundown?ticket=id-125": () => FIX(read ? "archive_rundown_read.html" : "archive_rundown_reading.html") } });
  const details = h.doc.querySelector("details[data-qa-rundown=id-125]");
  details.open = true;
  details.dispatchEvent({ type: "toggle", target: details });
  await settle();
  assert.equal(details.querySelector("[data-qa-rundown-body]").getAttribute("data-qa-rundown-state"), "reading");
  assert.equal(h.timers.length, 1);
  const config = JSON.parse(h.doc.querySelector("[data-qa-archives]").getAttribute("data-qa-archive-config"));
  assert.equal(h.timers[0].ms, config.retry_ms[0]);                          // the service's numbers, read from the page
  read = true;
  await h.runTimers();
  assert.equal(details.querySelector("[data-qa-rundown-body]").getAttribute("data-qa-rundown-state"), "read");
  assert.match(details.textContent, /All met\./);
  assert.equal(h.fetched.filter((url) => url.startsWith("/archive/rundown")).length, 2);
  details.dispatchEvent({ type: "toggle", target: details });
  await settle();
  assert.equal(h.fetched.filter((url) => url.startsWith("/archive/rundown")).length, 2);     // kept: not asked again
});

test("the open view's poll: the first ten are drawn again, below them nothing, and a ticket he is in stays", async () => {
  const h = harness({ routes: { "/archive/items?tab=p-p1": () => FIX("archive_section_moved.html") } });
  h.observer.reach(h.foot());
  await settle();
  assert.equal(h.keys().length, 20);
  const below = h.doc.getElementById("a-ACM-110");
  const before = h.doc.querySelector("[data-qa-archive]").getAttribute("data-qa-archive-version");
  const box = h.doc.getElementById("note-a-ACM-124");
  box.value = "about the reopened one";
  const changed = h.doc.getElementById("a-ACM-125");                          // its rundown was read since: drawn anew, unless he is in it
  changed.querySelector("details").open = true;
  assert.equal(h.archive.pollQuery(), "tab=p-p1&sub=archive");
  h.archive.answered("a version the page does not have");
  await settle();
  const now = h.keys();
  assert.deepEqual(now.slice(0, 3), ["a-ACM-126", "a-ACM-125", "a-ACM-124"]);  // ACM-124 left the Archive, and he is typing in it
  assert.ok(h.doc.getElementById("a-ACM-124").hasAttribute("data-qa-archive-gone"));
  assert.match(h.doc.getElementById("a-ACM-124").textContent, /ACM-124 has left the Archive/);
  assert.equal(h.doc.getElementById("note-a-ACM-124").value, "about the reopened one");
  assert.equal(h.doc.getElementById("a-ACM-110"), below);                    // below the first ten: not drawn again
  assert.equal(now.length, 21);
  assert.equal(h.doc.getElementById("a-ACM-125"), changed);                  // he is reading it: not drawn again
  // He is in two of them: the page keeps the version it had, so the next answer draws again.
  assert.equal(h.doc.querySelector("[data-qa-archive]").getAttribute("data-qa-archive-version"), before);
  box.value = "";
  changed.querySelector("details").open = false;
  h.archive.answered("again");
  await settle();
  assert.equal(h.doc.getElementById("a-ACM-124"), null);                     // he left it: it goes
  assert.notEqual(h.doc.getElementById("a-ACM-125"), changed);               // and the newer state is drawn
  assert.equal(h.doc.querySelector("[data-qa-archive]").getAttribute("data-qa-archive-version"),
               dom.page("<body>" + FIX("archive_section_moved.html") + "</body>").querySelector("[data-qa-archive]").getAttribute("data-qa-archive-version"));
  assert.equal(h.keys().length, 20);
});

test("ten more that overlap what the list already holds are not drawn twice", async () => {
  const h = harness({ routes: { "/archive/items?tab=p-p1&after=a-ACM-116&count=10": () => FIX("archive_more_1.html").replace(/a-ACM-115/g, "a-ACM-118") } });
  h.observer.reach(h.foot());
  await settle();
  assert.equal(h.keys().filter((one) => one === "a-ACM-118").length, 1);
  assert.equal(h.keys().length, 19);
});

test("with the switch off the page has no Archive and nothing of it starts", () => {
  const doc = dom.page(FIX("page.html"));
  assert.equal(api.startArchive({ location: { search: "" }, fetch: () => assert.fail("fetched") }, doc, {}), null);
});

test("Send again on a held note in the Archive draws the ticket's own block back, sent, with the focus on what it said", async () => {
  const doc = dom.page(FIX("archive_held_page.html"));
  const block = doc.getElementById("acts-a-ACM-117");
  assert.match(block.textContent, /may already have been sent/);
  const form = block.querySelectorAll("form").filter((one) => one.querySelector("input[name=resend]"))[0];
  const posted = [];
  const fields = (f) => ({ items: f.querySelectorAll("input").filter((one) => one.name).map((one) => [one.name, one.value]),
                           append(name, value) { this.items.push([name, value]); }, [Symbol.iterator]() { return this.items[Symbol.iterator](); } });
  await api.submitInPlace(form, form.querySelector("button"), {
    doc, DOMParser: dom.DOMParser, URLSearchParams, FormData: function (f) { return fields(f); },
    fetch: (url, init) => { posted.push([url, init.body]); return Promise.resolve({ ok: true, status: 200, text: () => Promise.resolve(FIX("archive_resend_answer.html")) }); },
  });
  assert.equal(posted[0][0], "/notify");
  assert.match(posted[0][1], /resend=yes/);
  const now = doc.getElementById("acts-a-ACM-117");
  assert.notEqual(now, block);
  assert.match(now.textContent, /Sent to the team by alice on/);
  assert.doesNotMatch(now.textContent, /may already have been sent/);
  assert.ok(now.querySelector("textarea[name=note]"));                       // the box is back
  assert.equal(doc.activeElement, now.querySelector(".qa-result"));
  assert.equal(doc.getElementById("acts-top").textContent.trim(), "");       // nothing said out of view
});

// --- W-H7's security pass: a hidden tab asks nothing, and a closed opener's summary holds nothing ---

function hide(h) { h.doc.visibilityState = "hidden"; h.doc.dispatchEvent({ type: "visibilitychange" }); }
function show(h) { h.doc.visibilityState = "visible"; h.doc.dispatchEvent({ type: "visibilitychange" }); }
async function readingRundown(h) {
  const details = h.doc.querySelector("details[data-qa-rundown=id-125]");
  details.open = true;
  details.dispatchEvent({ type: "toggle", target: details });
  await settle();
  return () => h.fetched.filter((url) => url.startsWith("/archive/rundown")).length;
}

test("the Archive's short retries wait while the tab is hidden, and are made when it is in front again", async () => {
  const h = harness({ routes: { "/archive/rundown?ticket=id-125": () => FIX("archive_rundown_reading.html") } });
  const asks = await readingRundown(h);
  assert.equal(asks(), 1);
  hide(h);
  h.timers.shift().fn();                                                    // the retry falls due while hidden
  await settle();
  assert.equal(asks(), 1);
  assert.equal(h.timers.length, 0);
  h.observer.reach(h.foot());                                               // nor does the end of the list load more
  await settle();
  assert.equal(h.fetched.filter(more).length, 0);
  show(h);
  await settle();
  assert.equal(asks(), 2);                                                  // made at once, and the next retry is set
  assert.equal(h.timers.length, 1);
});

test("focus on a closed opener's summary does not keep an archived ticket that left: it goes, and the focus is on the next one's title link", async () => {
  const h = harness({ routes: { "/archive/items?tab=p-p1": () => FIX("archive_section_moved.html") } });
  const gone = h.doc.getElementById("a-ACM-124");
  gone.querySelector("summary").focus();
  h.archive.answered("a version the page does not have");
  await settle();
  assert.equal(h.doc.getElementById("a-ACM-124"), null);
  const after = h.doc.getElementById(h.keys()[h.keys().indexOf("a-ACM-125") + 1]);
  assert.equal(h.doc.activeElement, after.querySelector("h3 a"));
  assert.equal(h.doc.lost.length, 0);                                       // handed on before it went, never dropped
});

test("focus on a closed opener's summary of an archived ticket that changed: it is drawn again, the focus on the same summary", async () => {
  const h = harness({ routes: { "/archive/items?tab=p-p1": () => FIX("archive_section_moved.html") } });
  const changed = h.doc.getElementById("a-ACM-125");
  changed.querySelector("summary").focus();
  h.archive.answered("a version the page does not have");
  await settle();
  const now = h.doc.getElementById("a-ACM-125");
  assert.notEqual(now, changed);
  assert.equal(h.doc.activeElement, now.querySelector("summary"));
});

test("a retry that finds him signed out is the last, and the page is told", async () => {
  let told = 0;
  const doc = dom.page(FIX("archive_page.html"));
  const fetched = [], timers = [];
  const win = { location: { search: "?tab=p-p1&sub=archive" }, history: { replaceState: () => undefined }, DOMParser: dom.DOMParser,
    setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; }, clearTimeout: () => undefined,
    fetch: (url) => { fetched.push(url); return Promise.resolve(fetched.length === 1
      ? { ok: true, status: 200, text: () => Promise.resolve(FIX("archive_rundown_reading.html")) }
      : { ok: false, status: 401, text: () => Promise.resolve('{"signed_in": false}') }); } };
  const signedOut = (response) => { if (response.status !== 401) return false; told += 1; return true; };
  api.startArchive(win, doc, { IntersectionObserver: FakeObserver, signedOut });
  const details = doc.querySelector("details[data-qa-rundown=id-125]");
  details.open = true;
  details.dispatchEvent({ type: "toggle", target: details });
  await settle();
  assert.equal(timers.length, 1);                                           // being read: a retry is set
  timers.shift().fn();
  await settle();
  assert.equal(fetched.length, 2);
  assert.equal(told, 1);
  while (timers.length) { timers.shift().fn(); await settle(); }
  assert.equal(fetched.length, 2);                                          // no retry after that
});

test("signed out, learned by the page's own poll: an Archive retry that falls due afterwards is not made", async () => {
  const doc = dom.page(FIX("archive_page.html"));
  const fetched = [], timers = [];
  const win = { document: doc, location: { search: "?tab=p-p1&sub=archive" }, history: { replaceState: () => undefined }, DOMParser: dom.DOMParser,
    IntersectionObserver: FakeObserver, addEventListener: () => undefined, scrollBy: () => undefined,
    setTimeout: (fn, ms) => { const one = { fn, ms, cleared: false }; timers.push(one); return one; },
    clearTimeout: (one) => { if (one) one.cleared = true; },
    fetch: (url) => {
      fetched.push(url);
      if (url.startsWith("/view/version")) return Promise.resolve({ ok: false, status: 401, json: () => Promise.resolve({ signed_in: false }), text: () => Promise.resolve('{"signed_in": false}') });
      return Promise.resolve({ ok: true, status: 200, text: () => Promise.resolve(url.startsWith("/archive/rundown") ? FIX("archive_rundown_reading.html") : "") });
    } };
  win.parent = win;
  api.start(win, doc);
  const details = doc.querySelector("details[data-qa-rundown=id-125]");
  details.open = true;
  details.dispatchEvent({ type: "toggle", target: details });
  await settle();
  const rundowns = () => fetched.filter((url) => url.startsWith("/archive/rundown")).length;
  assert.equal(rundowns(), 1);                                              // being read: a retry is set
  const poll = JSON.parse(doc.querySelector("#qa-refresh").getAttribute("data-qa-refresh")).poll_ms;
  timers.filter((one) => one.ms === poll && !one.cleared)[0].fn();          // the poll is told he is signed out
  await settle();
  assert.match(doc.querySelector("[data-qa-said]").textContent, /You have been signed out/);
  for (let i = 0; i < timers.length; i += 1) { if (!timers[i].cleared && !timers[i].ran && timers[i].ms !== poll) { timers[i].ran = true; timers[i].fn(); await settle(); } }
  assert.equal(rundowns(), 1, "the retry is not made");
  assert.equal(fetched.filter((url) => url.startsWith("/view/")).length, 1, "nor another poll");
});
