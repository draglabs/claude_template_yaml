const test = require("node:test");
const assert = require("node:assert/strict");
const api = require("../../qa/static/chat.js");

test("the body is the form token and the whole conversation as JSON in one field", () => {
  const body = api.buildBody([{ role: "user", content: "a" }, { role: "assistant", content: "b" }], "what is ACM-1?", "tok", URLSearchParams);
  const fields = new URLSearchParams(body);
  assert.equal(fields.get("csrf_token"), "tok");
  assert.deepEqual(JSON.parse(fields.get("conversation")),
    [{ role: "user", content: "a" }, { role: "assistant", content: "b" }, { role: "user", content: "what is ACM-1?" }]);
  assert.deepEqual([...fields.keys()].sort(), ["conversation", "csrf_token"]);
});

test("nothing is sent empty, past the turns carried, or past the form's size", () => {
  assert.equal(api.refusal([], "  ", 20, "x"), "Type a question first.");
  assert.match(api.refusal(new Array(20).fill({}), "q", 20, "x"), /most messages/);
  assert.match(api.refusal([], "q", 20, "x".repeat(api.MAX_BODY + 1)), /longer than the chat carries/);
  assert.equal(api.refusal([], "q", 20, "x"), "");
  // non-ASCII text grows when URL-encoded; the check counts the encoded body
  const big = api.buildBody([], "語".repeat(7000), "t", URLSearchParams);
  assert.ok(big.length > api.MAX_BODY);
});

test("lines are split on newlines and a partial line waits for the rest", () => {
  assert.deepEqual(api.splitLines('{"a":1}\n{"b"'), { lines: ['{"a":1}'], rest: '{"b"' });
  assert.deepEqual(api.splitLines("\n\n"), { lines: [], rest: "" });
});

test("only the three kinds of line are read; anything else is ignored", () => {
  assert.deepEqual(api.readLine('{"t":"text","v":"hi"}'), { t: "text", v: "hi" });
  assert.equal(api.readLine('{"t":"done","html":"<div></div>"}').t, "done");
  assert.equal(api.readLine('{"t":"stop","sentence":"No."}').sentence, "No.");
  assert.equal(api.readLine('{"t":"text","v":3}'), null);
  assert.equal(api.readLine('{"t":"eval","v":"x"}'), null);
  assert.equal(api.readLine("not json"), null);
  assert.equal(api.readLine("null"), null);
});

test("an answer that is not a stream of lines is one sentence by its status", () => {
  assert.match(api.sentenceFor(403), /nothing was sent/);
  assert.match(api.sentenceFor(413), /longer than the chat carries/);
  assert.match(api.sentenceFor(500), /did not answer/);
});
