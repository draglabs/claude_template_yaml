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
