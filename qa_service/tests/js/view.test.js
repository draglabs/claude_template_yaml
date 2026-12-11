const test = require("node:test");
const assert = require("node:assert/strict");
const api = require("../../qa/static/view.js");

const parent = {};

test("the parents are the origins the page names", () => {
  assert.deepEqual(api.parseOrigins("https://a.test  https://b.test"), ["https://a.test", "https://b.test"]);
  assert.deepEqual(api.parseOrigins(""), []);
  assert.deepEqual(api.parseOrigins(null), []);
});

test("a close message counts only from a named origin and the parent window", () => {
  const origins = ["https://dev.one.test"];
  const good = { origin: "https://dev.one.test", source: parent, data: "qa:close" };
  assert.equal(api.isClose(good, origins, parent), true);
  assert.equal(api.isClose({ ...good, origin: "https://evil.test" }, origins, parent), false);
  assert.equal(api.isClose({ ...good, source: {} }, origins, parent), false);
  assert.equal(api.isClose({ ...good, data: "qa:ready" }, origins, parent), false);
  assert.equal(api.isClose(good, [], parent), false);
});

test("a message is posted to each named origin, never to *", () => {
  const sent = [];
  api.post({ postMessage: (m, o) => sent.push([m, o]) }, "qa:ready", ["https://a.test", "https://b.test"]);
  assert.deepEqual(sent, [["qa:ready", "https://a.test"], ["qa:ready", "https://b.test"]]);
  sent.length = 0;
  api.post({ postMessage: (m, o) => sent.push([m, o]) }, "qa:ready", []);
  assert.deepEqual(sent, []);
});

test("the frame posts to the one origin that is framing it, when the browser says which", () => {
  const origins = ["https://a.test", "https://b.test"];
  assert.deepEqual(api.targetOrigins("https://b.test", null, origins), ["https://b.test"]);
  assert.deepEqual(api.targetOrigins(null, "https://a.test/page?x=1", origins), ["https://a.test"]);
  assert.deepEqual(api.targetOrigins("https://evil.test", "https://b.test/", origins), ["https://b.test"]);
});

test("without a usable answer it posts to each named origin, and never to one that is not named", () => {
  const origins = ["https://a.test", "https://b.test"];
  assert.deepEqual(api.targetOrigins(null, "", origins), origins);
  assert.deepEqual(api.targetOrigins("https://evil.test", "not a url", origins), origins);
  assert.deepEqual(api.targetOrigins(null, null, []), []);
});

test("an answer is a section when it opens with one block that has an id", () => {
  assert.equal(api.sectionId('<div class="qa-acts" id="acts-t-ACM-1">\n  <p>x</p>'), "acts-t-ACM-1");
  assert.equal(api.sectionId('  \n<div id="acts-top" class="qa-acts">'), "acts-top");
  assert.equal(api.sectionId("<!doctype html><html>"), "");
  assert.equal(api.sectionId(""), "");
  assert.equal(api.sectionId(null), "");
});

// --- the in-place submit, run against small stand-ins for the form, FormData, fetch and the document ---

class FakeFormData {
  constructor(form) { this.items = form.entries.map((one) => one.slice()); }
  append(name, value) { this.items.push([name, value]); }
  [Symbol.iterator]() { return this.items[Symbol.iterator](); }
}

function node(id) {
  const made = { id, replaced: null, focused: null, children: [], attrs: {} };
  made.replaceWith = (other) => { made.replaced = other; };
  made.focus = (options) => { made.focused = options; };
  made.setAttribute = (name, value) => { made.attrs[name] = value; };
  made.querySelector = (selector) => (selector === ".qa-result" ? made.result || null : null);
  made.removeFailure = () => {};
  return made;
}

function button(name) { return { name, value: "v", disabled: false, getAttribute: () => null, closest: () => ({}) }; }

function setup(options = {}) {
  const old = node("acts-t-ACM-1");
  const fresh = node("acts-t-ACM-1");
  fresh.result = node("result");
  const section = { prepended: [], prepend(one) { this.prepended.push(one); }, querySelector: () => null,
                    querySelectorAll: (selector) => (selector === "button" ? form.buttons : []) };
  const form = {
    // An input named `action` shadows the form's `action` property, as in the real markup.
    action: { name: "action" },
    attrs: { action: "/press?frame=1" },
    getAttribute(name) { return this.attrs[name]; },
    entries: [["csrf_token", "tok"], ["note", "what he typed"], ["ticket", "id-1"], ["do", "save"]],
    matches: (selector) => selector === "form[data-qa-inplace]",
    closest: () => section,
    buttons: [button("do"), button("kind")],
    querySelectorAll() { return this.buttons; },
  };
  const calls = [];
  const doc = {
    getElementById: (id) => (id === "acts-t-ACM-1" && !options.gone ? old : null),
    importNode: (one) => one,
    createElement: () => ({ textContent: "", attrs: {}, children: [], setAttribute(name, value) { this.attrs[name] = value; },
                            appendChild(one) { this.children.push(one); } }),
  };
  const deps = {
    FormData: FakeFormData, URLSearchParams, doc,
    DOMParser: class { parseFromString() { return { body: { firstElementChild: options.noFresh ? null : fresh } }; } },
    fetch: (url, init) => {
      calls.push([url, init]);
      if (options.throws) return Promise.reject(new Error("network"));
      return Promise.resolve({ ok: options.ok !== false && !options.status, status: options.status || 200, text: () => Promise.resolve(options.html || '<div class="qa-acts" id="acts-t-ACM-1"></div>') });
    },
  };
  return { form, deps, calls, old, fresh, section };
}

test("the request carries the pressed button and goes to the form's action attribute, not an input named action", async () => {
  const { form, deps, calls } = setup();
  await api.submitInPlace(form, { name: "kind", value: "complete", getAttribute: () => null }, deps);
  assert.equal(calls.length, 1);
  const [url, init] = calls[0];
  assert.equal(url, "/press?frame=1");
  assert.equal(init.method, "POST");
  assert.equal(init.headers["X-Qa-Block"], "1");
  assert.equal(init.headers["Content-Type"], "application/x-www-form-urlencoded");
  const sent = new URLSearchParams(init.body);
  assert.equal(sent.get("kind"), "complete");
  assert.equal(sent.get("note"), "what he typed");
  assert.equal(sent.get("csrf_token"), "tok");
});

test("a button with a formaction sends the form there", async () => {
  const { form, deps, calls } = setup();
  await api.submitInPlace(form, { name: "", value: "", getAttribute: (name) => (name === "formaction" ? "/notify?frame=1" : null) }, deps);
  assert.equal(calls[0][0], "/notify?frame=1");
  assert.equal(new URLSearchParams(calls[0][1].body).has(""), false);
});

test("a form with no pressed button still posts its own fields", async () => {
  const { form, deps, calls } = setup();
  await api.submitInPlace(form, null, deps);
  assert.equal(new URLSearchParams(calls[0][1].body).get("do"), "save");
});

test("an answer that is one section replaces that section only and focus goes to its result sentence", async () => {
  const { form, deps, old, fresh } = setup();
  await api.submitInPlace(form, null, deps);
  assert.equal(old.replaced, fresh);
  assert.deepEqual(fresh.result.focused, { preventScroll: true });
  assert.equal(fresh.result.attrs.tabindex, "-1");
});

test("with no result sentence the section itself takes focus", async () => {
  const { form, deps, old, fresh } = setup();
  fresh.result = null;
  await api.submitInPlace(form, null, deps);
  assert.equal(old.replaced, fresh);
  assert.deepEqual(fresh.focused, { preventScroll: true });
  assert.equal(fresh.attrs.tabindex, "-1");
});

for (const [name, options] of [["a refusal status", { ok: false }], ["a thrown fetch", { throws: true }],
                               ["an answer that is not a section", { html: "<!doctype html><html></html>" }],
                               ["a section the page does not have", { gone: true }], ["an answer that parses to nothing", { noFresh: true }]]) {
  test(name + " leaves what he typed in place, says so in the section, and posts nothing again", async () => {
    const { form, deps, calls, old, section } = setup(options);
    await api.submitInPlace(form, { name: "kind", value: "complete", getAttribute: () => null }, deps);
    assert.equal(calls.length, 1);
    assert.equal(old.replaced, null);
    assert.equal(form.entries[1][1], "what he typed");
    assert.equal(section.prepended.length, 1);
    assert.match(section.prepended[0].textContent, /copy it/);
    assert.equal(section.prepended[0].attrs.role, "alert");
  });
}

test("the buttons are disabled while the request is in flight and enabled again on any answer", async () => {
  const { form, deps } = setup();
  let during = null;
  const real = deps.fetch;
  deps.fetch = (url, init) => { during = form.buttons.map((one) => one.disabled); return real(url, init); };
  await api.submitInPlace(form, form.buttons[1], deps);
  assert.deepEqual(during, [true, true]);
  assert.deepEqual(form.buttons.map((one) => one.disabled), [false, false]);
  deps.fetch = () => Promise.reject(new Error("network"));
  await api.submitInPlace(form, null, deps);
  assert.deepEqual(form.buttons.map((one) => one.disabled), [false, false]);
});

test("a second submit while one is in flight is ignored", async () => {
  const { form, deps, calls } = setup();
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  const real = deps.fetch;
  deps.fetch = (url, init) => gate.then(() => real(url, init));
  const first = api.submitInPlace(form, form.buttons[1], deps);
  const second = await api.submitInPlace(form, form.buttons[1], deps);
  assert.equal(second, undefined);
  release();
  await first;
  assert.equal(calls.length, 1);
});

test("the failure sentence says the request may have gone through and to copy the text first", async () => {
  const { form, deps, section } = setup({ ok: false });
  await api.submitInPlace(form, null, deps);
  assert.match(section.prepended[0].textContent, /may have gone through/);
  assert.match(section.prepended[0].textContent, /copy/i);
});

test("a refusal with 403 also offers a sign-in link that opens in a new tab", async () => {
  const { form, deps, section } = setup({ status: 403 });
  await api.submitInPlace(form, null, deps);
  const link = section.prepended[0].children[0];
  assert.equal(link.attrs.href, "/signin");
  assert.equal(link.attrs.target, "_blank");
  assert.match(link.attrs.rel, /noopener/);
});

test("a 403 says plainly that nothing was sent, keeps what he typed, and never says the request may have gone through", async () => {
  const { form, deps, calls, old, section } = setup({ status: 403 });
  await api.submitInPlace(form, null, deps);
  const said = section.prepended[0].textContent;
  assert.match(said, /signed out/);
  assert.match(said, /out of date/);
  assert.match(said, /NOTHING WAS SENT/);
  assert.match(said, /still in the box/);
  assert.doesNotMatch(said, /may have gone through/);
  assert.equal(section.prepended[0].children[0].attrs.href, "/signin");
  assert.equal(old.replaced, null);
  assert.equal(form.entries[1][1], "what he typed");
  assert.equal(calls.length, 1);
});

test("no answer at all says the request may have gone through, and offers no sign-in link", async () => {
  const { form, deps, section } = setup({ throws: true });
  await api.submitInPlace(form, null, deps);
  const said = section.prepended[0].textContent;
  assert.match(said, /No answer came back/);
  assert.match(said, /may have gone through/);
  assert.doesNotMatch(said, /NOTHING WAS SENT/);
  assert.equal(section.prepended[0].children.length, 0);
});

test("an answer the page cannot read says so and that the request may have gone through", async () => {
  for (const options of [{ html: "<!doctype html><html></html>" }, { noFresh: true }]) {
    const { form, deps, section } = setup(options);
    await api.submitInPlace(form, null, deps);
    assert.match(section.prepended[0].textContent, /cannot read/);
    assert.match(section.prepended[0].textContent, /may have gone through/);
    assert.doesNotMatch(section.prepended[0].textContent, /NOTHING WAS SENT/);
  }
});

test("any other error status says the service answered with an error and the request may have gone through", async () => {
  const { form, deps, section } = setup({ status: 500 });
  await api.submitInPlace(form, null, deps);
  assert.match(section.prepended[0].textContent, /answered with an error/);
  assert.match(section.prepended[0].textContent, /may have gone through/);
  assert.doesNotMatch(section.prepended[0].textContent, /NOTHING WAS SENT/);
});

// --- where a pressed ticket is: shown late, one section asked for, a few tries at most, never over what he has typed ---

function pendingNode(id, options = {}) {
  const made = { id, replaced: null, pending: options.pending !== false, focusInside: options.focusInside || false, fields: options.fields || [] };
  made.replaceWith = (other) => { made.replaced = other; };
  made.contains = (one) => Boolean(one) && one === made.focusInside;
  made.hasAttribute = (name) => name === "data-qa-pending" && made.pending;
  made.getAttribute = (name) => (name === "data-qa-pending" && made.pending ? (options.held ? "held" : "1") : null);
  made.querySelectorAll = (selector) => (/details|form/.test(selector) ? [] : made.fields);
  return made;
}

function pendingSetup(options = {}) {
  const field = options.dirty ? [{ type: "textarea", value: "typed", defaultValue: "" }]
    : options.clean ? [{ type: "textarea", value: "", defaultValue: "" }, { type: "checkbox", checked: false, defaultChecked: false },
      { type: "hidden", value: "tok", defaultValue: "tok" }] : [];
  const olds = (options.olds || ["acts-t-ACM-1"]).map((id) => pendingNode(id, { focusInside: options.typing ? "box" : false, fields: field, held: options.held }));
  const fresh = {};
  for (const id of options.fresh || ["acts-t-ACM-1"]) fresh[id] = pendingNode(id, { pending: options.stillPending === true, held: options.stillHeld });
  const calls = [];
  const live = olds.slice();           // what is on the page: a replaced section's place is taken by its replacement
  for (const one of olds) one.replaceWith = (other) => { one.replaced = other; live[live.indexOf(one)] = other; };
  const doc = {
    activeElement: options.typing ? "box" : null,
    querySelectorAll: (selector) => (selector === "[data-qa-pending]" ? live.filter((one) => one.pending) : []),
    importNode: (one) => pendingNode(one.id, { pending: one.pending, held: one.getAttribute("data-qa-pending") === "held" }),
  };
  const deps = {
    doc, sectionUrl: (key, held) => "/section?key=" + key + (held ? "&held=1" : "") + "&frame=1",
    DOMParser: class { parseFromString(html) {
      const id = /id="([^"]+)"/.exec(html);
      return { body: { firstElementChild: id ? fresh[id[1]] || null : null } };
    } },
    fetch: (url, init) => {
      calls.push([url, init]);
      if (options.throws) return Promise.reject(new Error("network"));
      const key = /key=([^&]+)/.exec(url)[1];
      return Promise.resolve({ ok: options.ok !== false, text: () => Promise.resolve('<div class="qa-acts" id="acts-' + key + '"></div>') });
    },
  };
  return { deps, calls, olds, fresh };
}

test("a section that is still being read is asked for alone and replaced by what it now says", async () => {
  const { deps, calls, olds } = pendingSetup();
  assert.equal(await api.refreshPressed(deps), 0);
  assert.equal(calls.length, 1);
  assert.equal(calls[0][0], "/section?key=t-ACM-1&frame=1");
  assert.equal(calls[0][1].method, "GET");
  assert.equal(olds[0].replaced.id, "acts-t-ACM-1");
  assert.equal(olds[0].replaced.pending, false);
});

test("each pending section is asked for by its own key", async () => {
  const { deps, calls } = pendingSetup({ olds: ["acts-t-ACM-1", "acts-t-ACM-3"], fresh: ["acts-t-ACM-1", "acts-t-ACM-3"] });
  await api.refreshPressed(deps);
  assert.deepEqual(calls.map((one) => one[0]).sort(), ["/section?key=t-ACM-1&frame=1", "/section?key=t-ACM-3&frame=1"]);
});

test("with nothing pending nothing is fetched", async () => {
  const { deps, calls } = pendingSetup({ olds: [] });
  assert.equal(await api.refreshPressed(deps), 0);
  assert.equal(calls.length, 0);
});

test("a section that is still pending after the swap is counted, so the next try is made", async () => {
  const { deps } = pendingSetup({ stillPending: true });
  assert.equal(await api.refreshPressed(deps), 1);
});

test("a section is not replaced when a box in it holds text that differs from what it started with; focus alone does not stop it (W-H4: what he is doing, not where focus sits)", async () => {
  const { deps, olds } = pendingSetup({ dirty: true });
  assert.equal(await api.refreshPressed(deps), 1);
  assert.equal(olds[0].replaced, null);
  const focused = pendingSetup({ typing: true });
  assert.equal(await api.refreshPressed(focused.deps), 0);
  assert.notEqual(focused.olds[0].replaced, null);
  const clean = pendingSetup({ clean: true });
  assert.equal(await api.refreshPressed(clean.deps), 0);
  assert.notEqual(clean.olds[0].replaced, null);
});

test("a section the answer does not hold is left as it is, and a refusal or a lost connection keeps it pending", async () => {
  const gone = pendingSetup({ fresh: [] });
  assert.equal(await api.refreshPressed(gone.deps), 1);
  assert.equal(gone.olds[0].replaced, null);
  for (const options of [{ ok: false }, { throws: true }]) {
    const { deps, olds } = pendingSetup(options);
    assert.equal(await api.refreshPressed(deps), 1);
    assert.equal(olds[0].replaced, null);
  }
});

test("the watch tries a small bounded number of times, each after its delay, and stops when nothing is pending", async () => {
  const { deps, calls } = pendingSetup({ stillPending: true });
  const waited = [];
  const queue = [];
  api.watchPressed(deps, [10, 20, 30], (task, ms) => { waited.push(ms); queue.push(task); });
  for (let round = 0; round < 6 && queue.length; round += 1) {
    queue.shift()();
    await new Promise((resolve) => setImmediate(resolve));
  }
  assert.deepEqual(waited, [10, 20, 30]);
  assert.equal(calls.length, 3);
  const settled = pendingSetup();
  const again = [];
  api.watchPressed(settled.deps, [10, 20, 30], (task) => again.push(task));
  again.shift()();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(again.length, 0);
  assert.equal(settled.calls.length, 1);
});

test("a watch that is no longer the latest stops, so a new press can start again from the first delay", async () => {
  const { deps, calls } = pendingSetup({ stillPending: true });
  let current = 1;
  const queue = [];
  api.watchPressed(deps, [10, 20, 30], (task) => queue.push(task), null, () => current === 1);
  current = 2;                          // a newer watch began
  queue.shift()();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(calls.length, 0);
  assert.equal(queue.length, 0);
});

test("the watch says when it has run its course", async () => {
  const { deps } = pendingSetup();
  let done = 0;
  const queue = [];
  api.watchPressed(deps, [10, 20], (task) => queue.push(task), () => { done += 1; });
  queue.shift()();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(done, 1);
  assert.equal(queue.length, 0);
});

test("an in-place answer that is still pending starts the watch, and one that is not does not", async () => {
  const { form, deps, fresh } = setup();
  const watched = [];
  deps.watch = () => watched.push(1);
  fresh.hasAttribute = (name) => name === "data-qa-pending";
  await api.submitInPlace(form, null, deps);
  assert.equal(watched.length, 1);
  const other = setup();
  other.deps.watch = () => watched.push(1);
  other.fresh.hasAttribute = () => false;
  await api.submitInPlace(other.form, null, other.deps);
  assert.equal(watched.length, 1);
});

test("a section that holds a press is asked for as held, so the answer says how the hold ended", async () => {
  const { deps, calls } = pendingSetup({ held: true });
  await api.refreshPressed(deps);
  assert.equal(calls[0][0], "/section?key=t-ACM-1&held=1&frame=1");
  const plain = pendingSetup();
  await api.refreshPressed(plain.deps);
  assert.equal(plain.calls[0][0], "/section?key=t-ACM-1&frame=1");
});

test("a held press is watched on its own, longer schedule: the first ask after 5 seconds, then every 10, for 5 minutes; a place that is being read keeps the short one", async () => {
  assert.equal(api.HELD_DELAYS_MS[0], 5000);
  assert.ok(api.HELD_DELAYS_MS.slice(1).every((ms) => ms === 10000));
  assert.equal(api.HELD_DELAYS_MS.reduce((sum, ms) => sum + ms, 0), 5000 + 29 * 10000);
  const { deps, calls } = pendingSetup({ held: true, stillPending: true, stillHeld: true });
  const waited = [];
  const queue = [];
  api.watchPressed(deps, [10, 20, 30], (task, ms) => { waited.push(ms); queue.push(task); }, null, null, [5, 6, 7, 8, 9]);
  for (let round = 0; round < 12 && queue.length; round += 1) {
    queue.shift()();
    await new Promise((resolve) => setImmediate(resolve));
  }
  assert.deepEqual(waited, [5, 6, 7, 8, 9]);           // five held tries: the short schedule did not cut it to three
  assert.equal(calls.length, 5);
  const place = pendingSetup({ stillPending: true });
  const short = [];
  api.watchPressed(place.deps, [10, 20, 30], (task, ms) => { short.push(ms); }, null, null, [5, 6, 7, 8, 9]);
  assert.deepEqual(short, [10]);
});

test("a held press that settles stops the watch: nothing more is asked once the section is no longer held", async () => {
  const { deps, calls } = pendingSetup({ held: true });
  const queue = [];
  let done = 0;
  api.watchPressed(deps, [10, 20, 30], (task) => queue.push(task), () => { done += 1; }, null, [5, 6, 7, 8, 9]);
  queue.shift()();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(calls.length, 1);
  assert.equal(queue.length, 0);
  assert.equal(done, 1);
});

test("the held schedule is five minutes", () => {
  assert.equal(api.HELD_DELAYS_MS.length, 30);
});

// --- what the person is doing (busy), and the real page's wiring ---

function sectionNode(options = {}) {
  const forms = (options.forms || []);
  const node = {
    id: "acts-t-ACM-1", replaced: null, pending: options.pending !== false, held: options.held !== false,
    fields: options.fields || [], open: options.open || 0,
    querySelectorAll: (selector) => {
      if (selector === "form") return forms;
      if (selector === "details[open]") return new Array(node.open).fill({});
      if (selector === "textarea, input") return node.fields;
      return [];
    },
    getAttribute: (name) => (name === "data-qa-pending" && node.pending ? (node.held ? "held" : "1") : null),
    hasAttribute: (name) => name === "data-qa-pending" && node.pending,
    contains: () => false,
    replaceWith: (other) => { node.replaced = other; },
  };
  node.closest = () => node;
  return node;
}

test("busy is true for text in the notes box, a press or note in flight, or an opener that is open, and for nothing else", () => {
  assert.equal(api.busy(sectionNode()), false);
  assert.equal(api.busy(sectionNode({ fields: [{ type: "textarea", value: "typed", defaultValue: "" }] })), true);
  assert.equal(api.busy(sectionNode({ fields: [{ type: "textarea", value: "", defaultValue: "" }] })), false);
  assert.equal(api.busy(sectionNode({ open: 1 })), true);
  const form = {};
  const flying = sectionNode({ forms: [form] });
  assert.equal(api.busy(flying), false);
  api.markInFlight(form);
  assert.equal(api.busy(flying), true);
});

test("focus on the result sentence, or anywhere in the section, does not make it busy and does not stop the swap", async () => {
  const section = sectionNode();
  const sentence = {};
  section.contains = (one) => one === sentence;
  assert.equal(api.busy(section), false);
  const { deps, olds } = pendingSetup({ held: true });
  deps.doc.activeElement = "result";
  olds[0].contains = (one) => one === "result";
  assert.equal(await api.refreshPressed(deps), 0);
  assert.notEqual(olds[0].replaced, null);
});

test("a section the person is busy in is not replaced, is tried again at the next ask, and nothing typed is lost", async () => {
  const { deps, olds } = pendingSetup({ held: true, dirty: true });
  assert.equal(await api.refreshPressed(deps), 1);
  assert.equal(olds[0].replaced, null);
  olds[0].fields[0].value = "";                        // he cleared the box (or sent it): the next ask replaces it
  assert.equal(await api.refreshPressed(deps), 0);
  assert.notEqual(olds[0].replaced, null);
});

function realPage(options = {}) {
  const timers = [];
  const fetched = [];
  const held = sectionNode({ held: options.held !== false });
  const doc = {
    readyState: "complete", activeElement: null,
    addEventListener: () => {},
    querySelectorAll: (selector) => (selector === "[data-qa-pending]" ? [held] : []),
    importNode: (one) => one,
    body: { getAttribute: () => null },
  };
  held.id = "acts-t-ACM-1";
  const win = {
    document: doc, location: { search: "" }, history: null, addEventListener: () => {}, parent: null,
    fetch: (url) => { fetched.push(url); return Promise.resolve({ ok: true, text: () => Promise.resolve('<div id="acts-t-ACM-1"></div>') }); },
    setTimeout: (task, ms) => { timers.push([task, ms]); },
    DOMParser: class { parseFromString() { return { body: { firstElementChild: sectionNode({ held: options.held !== false }) } }; } },
    FormData: class {}, URLSearchParams: class {},
  };
  win.parent = win;
  return { win, doc, timers, fetched, held };
}

test("the real page watches a held press on the held schedule: 5 seconds, then every 10, and asks for it as held", async () => {
  const { win, doc, timers, fetched } = realPage();
  api.start(win, doc);
  assert.equal(timers.length, 1);
  assert.equal(timers[0][1], 5000);
  timers[0][0]();
  await new Promise((resolve) => setImmediate(resolve));
  await new Promise((resolve) => setImmediate(resolve));
  assert.match(fetched[0], /^\/section\?key=t-ACM-1&held=1/);
  assert.equal(timers.length, 2);
  assert.equal(timers[1][1], 10000);
});

test("the real page watches a place that is being read on the short schedule and does not ask it as held", async () => {
  const { win, doc, timers, fetched } = realPage({ held: false });
  api.start(win, doc);
  assert.equal(timers[0][1], 4000);
  timers[0][0]();
  await new Promise((resolve) => setImmediate(resolve));
  assert.doesNotMatch(fetched[0], /held=1/);
});

test("a held section says that the page is asking by itself, and when it has stopped asking says to reload", () => {
  const lines = [];
  const doc = { createElement: () => { const p = { className: "", textContent: "" }; lines.push(p); return p; } };
  const section = sectionNode();
  section.appendChild = (one) => { section.line = one; };
  section.querySelector = () => null;
  api.watchLine(section, doc, api.WATCHING);
  assert.match(section.line.textContent, /asking the board again by itself/);
  api.watchLine(section, doc, api.STOPPED);
  assert.match(section.line.textContent, /stopped asking.*reload/);
});

test("when the held schedule has run out the section says the page has stopped asking and to reload", async () => {
  const section = sectionNode();
  section.appendChild = (one) => { section.line = one; };
  section.querySelector = () => null;
  const doc = { createElement: () => ({ className: "", textContent: "" }), querySelectorAll: () => [section] };
  const queue = [];
  const deps = { doc, sectionUrl: () => "/s", DOMParser: class { parseFromString() { return { body: { firstElementChild: null } }; } },
                 fetch: () => Promise.resolve({ ok: false }) };
  api.watchPressed(deps, [10], (task) => queue.push(task), null, null, [5]);
  assert.match(section.line.textContent, /asking the board again by itself/);
  queue.shift()();
  await new Promise((resolve) => setImmediate(resolve));
  await new Promise((resolve) => setImmediate(resolve));
  assert.match(section.line.textContent, /stopped asking the board; reload it to ask again/);
});

// --- W-H4 retry 2 (R4): the poll moves focus to the new result sentence only when focus was in the replaced section or nowhere ---

function focusSetup(active) {
  const body = { name: "body" };
  const said = { focused: 0, attrs: {}, setAttribute(name, value) { this.attrs[name] = value; }, focus() { this.focused += 1; } };
  const inside = { name: "a box in the held section" };
  const old = {
    id: "acts-t-ACM-1", replaced: null,
    getAttribute: (name) => (name === "data-qa-pending" ? "held" : null),
    hasAttribute: (name) => name === "data-qa-pending",
    querySelectorAll: () => [],
    contains: (one) => one === inside,
    closest: () => null,
  };
  old.replaceWith = (other) => { old.replaced = other; };
  const fresh = { id: "acts-t-ACM-1" };
  const imported = { hasAttribute: () => false, querySelector: (selector) => (selector === ".qa-result" ? said : null) };
  const targets = { nothing: null, body, inside, other: { name: "ticket B's notes box" } };
  const doc = {
    body, activeElement: targets[active],
    querySelectorAll: (selector) => (selector === "[data-qa-pending]" && !old.replaced ? [old] : []),
    importNode: () => imported,
  };
  const deps = {
    doc, sectionUrl: (key) => "/section?key=" + key + "&held=1",
    DOMParser: class { parseFromString() { return { body: { firstElementChild: fresh } }; } },
    fetch: () => Promise.resolve({ ok: true, text: () => Promise.resolve('<div class="qa-acts" id="acts-t-ACM-1"></div>') }),
  };
  return { deps, said, old };
}

test("a poll that replaces a section leaves focus alone when it sits in a field, button or link of another section", async () => {
  const { deps, said, old } = focusSetup("other");
  assert.equal(await api.refreshPressed(deps), 0);
  assert.notEqual(old.replaced, null);
  assert.equal(said.focused, 0);
});

test("a poll that replaces a section moves focus to its new result sentence when focus was inside it, on the body, or nowhere", async () => {
  for (const where of ["inside", "body", "nothing"]) {
    const { deps, said, old } = focusSetup(where);
    assert.equal(await api.refreshPressed(deps), 0, where);
    assert.notEqual(old.replaced, null, where);
    assert.equal(said.focused, 1, where);
    assert.equal(said.attrs.tabindex, "-1", where);
  }
});

test("an opener open anywhere in the section's ticket makes it busy, not only one inside the section", () => {
  const section = sectionNode();
  const ticket = { querySelectorAll: (selector) => (selector === "details[open]" ? [{}] : []) };
  section.closest = (selector) => (selector === "article" ? ticket : null);
  assert.equal(api.busy(section), true);
  const closed = sectionNode();
  closed.closest = (selector) => (selector === "article" ? { querySelectorAll: () => [] } : null);
  assert.equal(api.busy(closed), false);
});

test("the section watches are the script's own unless a try run's page body gives shorter ones (W-H13 fix 1)", () => {
  const body = (value) => ({ getAttribute: (name) => (name === "data-qa-watch" ? value : null) });
  assert.deepEqual(api.watchDelays(body(null)), { pending: [4000, 12000, 30000], held: api.HELD_DELAYS_MS });
  assert.equal(api.HELD_DELAYS_MS.length, 30);
  assert.deepEqual(api.watchDelays(body('{"held_ms": [1000, 2000], "pending_ms": [500]}')), { pending: [500], held: [1000, 2000] });
});

// The stand-in document itself: a failed assertion about one of its nodes must end. Node's assert prints both values to any depth; with
// a node's links upward in reach that walk is every path through the page, which ran one failing test to hundreds of gigabytes.
test("the stand-in document: a node prints as its own subtree, so a failing assertion about an element is bounded", () => {
  const dom = require("./mini_dom.js");
  const util = require("node:util");
  const fs = require("node:fs");
  const path = require("node:path");
  const html = fs.readFileSync(path.join(__dirname, "fixtures", "page.html"), "utf8");
  const doc = dom.page(html);
  const deep = doc.querySelector("textarea");
  assert.deepEqual(Object.keys(deep).filter((key) => key === "parentNode" || key === "ownerDocument"), []);
  assert.equal(deep.parentNode.contains(deep), true);                       // the links are still there
  assert.equal(deep.ownerDocument, doc);
  // As assert's own message is built (lib/internal/assert/assertion_error.js), for the element and for the whole page.
  const printed = (value) => util.inspect(value, { compact: false, customInspect: false, depth: 1000, maxArrayLength: Infinity, showHidden: false, showProxy: false, sorted: true, getters: true });
  assert.ok(printed(deep).length < 5000);
  assert.ok(printed(doc.body).length < 40 * html.length);
});
