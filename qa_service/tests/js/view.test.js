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

function button(name) { return { name, value: "v", disabled: false, getAttribute: () => null }; }

function setup(options = {}) {
  const old = node("acts-t-ACM-1");
  const fresh = node("acts-t-ACM-1");
  fresh.result = node("result");
  const section = { prepended: [], prepend(one) { this.prepended.push(one); }, querySelector: () => null };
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
