const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const source = fs.readFileSync(path.join(__dirname, "..", "..", "qa", "static", "bubble.js"), "utf8");
// The served script is "(" + body + ")(" + config + ");". Here the config is passed in by hand.
const config = { dev_origins: ["https://dev.one.test"], release_url: null };
const api = new Function("return (" + source + ")")()(config);

test("same site: the last two labels agree", () => {
  assert.equal(api.sameSite("dev.one.test", "qa.one.test"), true);
  assert.equal(api.sameSite("one.test", "qa.one.test"), true);
  assert.equal(api.sameSite("dev.one.test", "qa.two.test"), false);
  assert.equal(api.sameSite("localhost", "localhost"), false);
  assert.equal(api.sameSite("10.0.0.1", "192.0.0.1"), false);
  assert.equal(api.sameSite("DEV.One.Test", "qa.one.test"), true);
});

test("a page draws the bubble only when its origin is in the list", () => {
  assert.equal(api.shouldDraw("https://dev.one.test", config), true);
  assert.equal(api.shouldDraw("https://dev.two.test", config), false);
  assert.equal(api.shouldDraw("https://dev.one.test.evil.test", config), false);
  assert.equal(api.shouldDraw("https://dev.one.test", { dev_origins: [] }), false);
  assert.equal(api.shouldDraw("https://dev.one.test", null), false);
  assert.equal(api.shouldDraw("https://dev.one.test", { dev_origins: "https://dev.one.test" }), false);
});

test("a message counts only from the service's origin and the frame's own window", () => {
  const frame = {};
  const good = { origin: "https://qa.one.test", source: frame, data: "qa:close" };
  assert.equal(api.messageKind(good, "https://qa.one.test", frame), "qa:close");
  assert.equal(api.messageKind({ ...good, data: "qa:ready" }, "https://qa.one.test", frame), "qa:ready");
  assert.equal(api.messageKind({ ...good, origin: "https://evil.test" }, "https://qa.one.test", frame), null);
  assert.equal(api.messageKind({ ...good, source: {} }, "https://qa.one.test", frame), null);
  assert.equal(api.messageKind({ ...good, data: "qa:other" }, "https://qa.one.test", frame), null);
  assert.equal(api.messageKind({ ...good, data: { type: "qa:close" } }, "https://qa.one.test", frame), null);
  assert.equal(api.messageKind(good, "https://qa.one.test", null), null);
});

test("the second button is a plain link that opens in the top window, and only with a release address", () => {
  assert.deepEqual(api.releaseLink({ release_url: "https://release.one.test/" }), { href: "https://release.one.test/", target: "_top" });
  assert.equal(api.releaseLink({ release_url: null }), null);
  assert.equal(api.releaseLink({ release_url: "http://release.one.test/" }), null);
});

test("the release address is used only when it is an https address", () => {
  assert.equal(api.releaseUrl({ release_url: "https://release.one.test/" }), "https://release.one.test/");
  assert.equal(api.releaseUrl({ release_url: "http://release.one.test/" }), null);
  assert.equal(api.releaseUrl({ release_url: "javascript:alert(1)" }), null);
  assert.equal(api.releaseUrl({ release_url: null }), null);
  assert.equal(api.releaseUrl({}), null);
});

test("the service's origin is read from the script's own address", () => {
  assert.equal(api.serviceOrigin("https://qa.one.test/bubble.js"), "https://qa.one.test");
  assert.equal(api.serviceOrigin("not a url"), null);
});

function fakeDocument(body, existing) {
  const listeners = {};
  return {
    body,
    listeners,
    querySelector: () => existing || null,
    addEventListener: (type, fn) => { listeners[type] = fn; },
  };
}
const win = { location: { origin: "https://dev.one.test" } };
const script = { src: "https://qa.one.test/bubble.js" };

test("it draws when the page is listed and the body exists", () => {
  const drawn = [];
  assert.equal(api.start(fakeDocument({}), win, script, config, (...a) => drawn.push(a)), true);
  assert.equal(drawn.length, 1);
  assert.equal(drawn[0][2], "https://qa.one.test");
});

test("it draws nothing on a page that is not listed, or from a script with no address", () => {
  const drawn = [];
  const other = { location: { origin: "https://dev.two.test" } };
  assert.equal(api.start(fakeDocument({}), other, script, config, () => drawn.push(1)), false);
  assert.equal(api.start(fakeDocument({}), win, null, config, () => drawn.push(1)), false);
  assert.equal(drawn.length, 0);
});

test("run before the body exists, it waits for DOMContentLoaded", () => {
  const drawn = [];
  const doc = fakeDocument(null);
  api.start(doc, win, script, config, () => drawn.push(1));
  assert.equal(drawn.length, 0);
  doc.body = {};
  doc.listeners.DOMContentLoaded();
  assert.equal(drawn.length, 1);
});

test("a second include draws no second bubble", () => {
  const drawn = [];
  api.start(fakeDocument({}, {}), win, script, config, () => drawn.push(1));
  assert.equal(drawn.length, 0);
});

test("focus that leaves the bubble's own host is pulled back", () => {
  const host = {};
  assert.equal(api.focusEscaped({}, host), true);
  assert.equal(api.focusEscaped(host, host), false);
});

function fakeDom() {
  const el = (tag) => ({ tag, children: [], attrs: {}, className: "", style: { setProperty() {} },
    setAttribute(k, v) { this.attrs[k] = v; }, appendChild(c) { this.children.push(c); return c; },
    insertBefore(c) { this.children.push(c); }, removeChild() {}, addEventListener() {}, focus() {},
    attachShadow() { this.shadow = el("shadow"); return this.shadow; } });
  const body = el("body");
  return { doc: { createElement: el, body, querySelector() { return null; }, addEventListener() {} },
           win: { location: { hostname: "dev.one.test", origin: "https://dev.one.test" }, addEventListener() {}, setTimeout() {}, innerWidth: 1000 }, body };
}

test("the drawn second button is a plain link to the release address in the top window, and only when the preamble carries one", () => {
  const withRelease = fakeDom();
  api.draw(withRelease.doc, withRelease.win, "https://qa.one.test", { dev_origins: ["https://dev.one.test"], release_url: "https://release.one.test/" });
  const links = withRelease.body.children[0].shadow.children.filter((one) => one.tag === "a");
  assert.equal(links.length, 2);
  assert.equal(links[0].href, "https://qa.one.test/");
  assert.equal(links[1].href, "https://release.one.test/");
  assert.equal(links[1].target, "_top");
  assert.equal(links[1].rel, "noopener");
  const without = fakeDom();
  api.draw(without.doc, without.win, "https://qa.one.test", { dev_origins: ["https://dev.one.test"], release_url: null });
  assert.equal(without.body.children[0].shadow.children.filter((one) => one.tag === "a").length, 1);
});
