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
