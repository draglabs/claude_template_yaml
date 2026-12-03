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
