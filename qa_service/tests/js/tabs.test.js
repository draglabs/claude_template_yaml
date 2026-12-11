const test = require("node:test");
const assert = require("node:assert/strict");
const api = require("../../qa/static/view.js");

// Small stand-ins: a panel and a tab link keep their attributes; the document finds them by selector kind.
function element(attrs) {
  const made = { attrs: Object.assign({}, attrs) };
  made.getAttribute = (name) => (name in made.attrs ? made.attrs[name] : null);
  made.setAttribute = (name, value) => { made.attrs[name] = value; };
  made.removeAttribute = (name) => { delete made.attrs[name]; };
  made.closest = (selector) => (selector === "a[data-qa-tab]" && "data-qa-tab" in made.attrs ? made : null);
  return made;
}

function page(ids, current, fieldValue) {
  const panels = ids.map((id) => element({ "data-qa-panel": id, hidden: id === current ? undefined : "" }));
  panels.forEach((one) => { if (one.attrs.hidden === undefined) delete one.attrs.hidden; });
  const links = ids.map((id) => element({ "data-qa-tab": id, href: "/?tab=" + encodeURIComponent(id) + "&frame=1" }));
  links.forEach((one) => { if (one.attrs["data-qa-tab"] === current) one.attrs["aria-current"] = "page"; });
  const fields = [element({ "data-qa-tab-field": "", value: fieldValue || current }), element({ "data-qa-tab-field": "", value: fieldValue || current })];
  fields.forEach((one) => { Object.defineProperty(one, "value", { get() { return one.attrs.value; }, set(v) { one.attrs.value = v; } }); });
  const doc = { querySelectorAll: (selector) => (selector === "[data-qa-panel]" ? panels : selector === "a[data-qa-tab]" ? links
                                                  : selector === "input[data-qa-tab-field]" ? fields : []) };
  return { doc, panels, links, fields };
}

function click(link, extra) {
  const event = Object.assign({ target: link, button: 0, defaultPrevented: false, prevented: false }, extra);
  event.preventDefault = () => { event.prevented = true; event.defaultPrevented = true; };
  return event;
}

function history() {
  const made = { replaced: [] };
  made.replaceState = (state, title, url) => made.replaced.push(url);
  return made;
}

test("showing a tab shows its panel only and marks its link as the current page", () => {
  const { doc, panels, links } = page(["planning", "p-a", "p-b"], "planning");
  assert.equal(api.showTab(doc, "p-b"), true);
  assert.deepEqual(panels.map((one) => "hidden" in one.attrs), [true, true, false]);
  assert.deepEqual(links.map((one) => one.attrs["aria-current"] || null), [null, null, "page"]);
});

test("a tab the page does not have changes nothing", () => {
  const { doc, panels } = page(["planning", "p-a"], "p-a");
  assert.equal(api.showTab(doc, 'p-"><script>'), false);
  assert.deepEqual(panels.map((one) => "hidden" in one.attrs), [true, false]);
});

test("a click on a tab link makes no request, is not followed, and puts the tab in the address, frame marker kept", () => {
  const { doc, links } = page(["planning", "p-a"], "planning");
  const h = history();
  const event = click(links[1]);
  assert.equal(api.tabClick(event, doc, h), true);
  assert.equal(event.prevented, true);
  assert.deepEqual(h.replaced, ["/?tab=p-a&frame=1"]);
  assert.equal("hidden" in links[0].attrs, false);
});

test("a click with a modifier, or without history, is left to the browser to follow the link", () => {
  const { doc, links } = page(["planning", "p-a"], "planning");
  for (const extra of [{ ctrlKey: true }, { metaKey: true }, { shiftKey: true }, { altKey: true }, { button: 1 }, { defaultPrevented: true }]) {
    const event = click(links[1], extra);
    assert.equal(api.tabClick(event, doc, history()), false);
    assert.equal(event.prevented, false);
  }
  const event = click(links[1]);
  assert.equal(api.tabClick(event, doc, null), false);
  assert.equal(event.prevented, false);
});

test("a click that is not on a tab link is not handled", () => {
  const { doc } = page(["planning"], "planning");
  assert.equal(api.tabClick(click(element({})), doc, history()), false);
});

test("a press in one tab replaces that tab's section, leaves another tab's typed text alone, and puts focus on the sentence", async () => {
  const { doc, panels } = page(["planning", "p-a"], "p-a");
  const typed = { value: "typed in the other tab", defaultValue: "" };      // a box in the hidden panel, never touched
  const old = { id: "acts-t-ACM-1", replaced: null };
  old.replaceWith = (one) => { old.replaced = one; };
  const result = { attrs: {}, focused: null, setAttribute(n, v) { this.attrs[n] = v; }, focus(o) { this.focused = o; } };
  const fresh = { id: "acts-t-ACM-1", hasAttribute: () => false, querySelector: (s) => (s === ".qa-result" ? result : null) };
  const section = { prepend() {}, querySelector: () => null, querySelectorAll: () => [] };
  const form = { attrs: { action: "/press?frame=1&tab=p-a" }, getAttribute(n) { return this.attrs[n]; }, entries: [["tab", "p-a"], ["note", ""]],
                 closest: () => section, querySelectorAll: () => [] };
  const calls = [];
  const deps = {
    FormData: class { constructor(f) { this.items = f.entries; } [Symbol.iterator]() { return this.items[Symbol.iterator](); } },
    URLSearchParams,
    doc: { getElementById: (id) => (id === old.id ? old : null), importNode: (one) => one, createElement: () => ({}) },
    DOMParser: class { parseFromString() { return { body: { firstElementChild: fresh } }; } },
    fetch: (url, init) => { calls.push([url, init]); return Promise.resolve({ ok: true, status: 200, text: () => Promise.resolve('<div id="acts-t-ACM-1"></div>') }); },
  };
  await api.submitInPlace(form, null, deps);
  assert.equal(old.replaced, fresh);
  assert.equal(new URLSearchParams(calls[0][1].body).get("tab"), "p-a");        // the tab rides with the post
  assert.deepEqual(result.focused, { preventScroll: true });                     // focus is where it was before tabs
  assert.equal(result.attrs.tabindex, "-1");
  assert.equal(typed.value, "typed in the other tab");
  assert.deepEqual(panels.map((one) => "hidden" in one.attrs), [true, false]);   // the press changed no tab
});

test("a form outside the panels (Run it again) carries the tab that is showing, so its redirect comes back to it", () => {
  const { doc, fields } = page(["planning", "p-a"], "p-a");
  assert.equal(api.showTab(doc, "planning"), true);
  assert.deepEqual(fields.map((one) => one.value), ["planning", "planning"]);
  assert.equal(api.showTab(doc, "nope"), false);
  assert.deepEqual(fields.map((one) => one.value), ["planning", "planning"]);      // an unknown tab changes nothing
});

test("a click on a tab link moves the tab field of such a form along with the panels", () => {
  const { doc, links, fields } = page(["planning", "p-a"], "p-a");
  assert.equal(api.tabClick(click(links[0]), doc, history()), true);
  assert.deepEqual(fields.map((one) => one.value), ["planning", "planning"]);
});

test("the page registers the click listener, and a click that reaches it switches tabs with no request", () => {
  const { doc, links, panels } = page(["planning", "p-a"], "planning");
  const listeners = {};
  doc.addEventListener = (type, fn) => { listeners[type] = fn; };
  doc.body = { getAttribute: () => null };
  const h = history();
  let fetched = 0;
  api.start({ history: h, fetch: () => { fetched += 1; }, location: { search: "" } }, doc);
  assert.equal(typeof listeners.click, "function");
  const event = click(links[1]);
  listeners.click(event);
  assert.equal(event.prevented, true);
  assert.deepEqual(h.replaced, ["/?tab=p-a&frame=1"]);
  assert.deepEqual(panels.map((one) => "hidden" in one.attrs), [true, false]);
  assert.equal(fetched, 0);
});
