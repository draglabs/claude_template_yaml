/* W-J12: the team round on the page. The real view.js, run against the service's own page, fragment and answer
   (tests/js/fixtures/lanes_team_*, drawn by the service: test_lanes_fixtures.py checks they still are) in a stand-in document. ACM-46
   carries fdr_blocked (Open to answer), ACM-47 is slow In progress (Ask the team). */
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const dom = require("./mini_dom.js");
const api = require("../../qa/static/view.js");

const FIX = (name) => fs.readFileSync(path.join(__dirname, "fixtures", name), "utf8");
const settle = async () => { for (let i = 0; i < 20; i += 1) await new Promise((resolve) => setImmediate(resolve)); };

class FieldsOf {
  constructor(form) { this.items = form.querySelectorAll("input, textarea").filter((one) => one.name).map((one) => [one.name, one.value]); }
  append(name, value) { this.items.push([name, value]); }
  [Symbol.iterator]() { return this.items[Symbol.iterator](); }
}

function harness(options = {}) {
  const doc = dom.page(options.html || FIX("lanes_team_page.html"));
  const fetched = [], replaced = [], timers = [];
  const media = { matches: options.wide !== false, listeners: [], addEventListener(type, fn) { this.listeners.push(fn); } };
  const answers = {
    version: () => ({ status: 200, body: JSON.stringify({ version: "moved", ages: 6000000, heard: "Heard.", board_ok: true, signed_in: true }) }),
    board: () => ({ status: 200, body: FIX("lanes_team_fragment_gone.html") }),
    asked: () => ({ status: 200, body: FIX("lanes_team_asked.html") }),
  };
  const win = {
    document: doc, location: { search: "?tab=p-p1" }, history: { replaceState: (s, t, url) => replaced.push(url) },
    DOMParser: dom.DOMParser, FormData: FieldsOf, URLSearchParams,
    matchMedia: (query) => { media.query = query; return media; },
    setTimeout: (fn, ms) => { const one = { fn, ms, cleared: false }; timers.push(one); return one; },
    clearTimeout: (one) => { if (one) one.cleared = true; },
    scrollBy: () => {}, addEventListener: () => {},
    fetch: (url, init) => {
      fetched.push(url);
      const which = url.startsWith("/view/version") ? "version" : url.startsWith("/view/board") ? "board" : url.startsWith("/view/asked") ? "asked" : "other";
      if (!answers[which]) return Promise.resolve({ ok: true, status: 200, text: () => Promise.resolve("") });
      const answer = answers[which]();
      return Promise.resolve({ ok: answer.status < 300, status: answer.status, redirected: false, url,
                               json: () => Promise.resolve(JSON.parse(answer.body)), text: () => Promise.resolve(answer.body) });
    },
  };
  win.parent = win;
  api.start(win, doc);
  return { doc, win, fetched, replaced, media, answers, timers };
}

const card = (doc, id) => doc.querySelectorAll("li[data-qa-card]").filter((one) => one.getAttribute("data-qa-card") === "t-" + id)[0];
const article = (doc, id) => doc.querySelectorAll("article[data-qa-card-of]").filter((one) => one.getAttribute("data-qa-card-of") === "t-" + id)[0];
const click = (doc, el) => { const event = { type: "click", target: el, button: 0 }; el.dispatchEvent(event); return event; };
const turn = async (h, wide) => { h.media.matches = wide; h.media.listeners.forEach((fn) => fn({ matches: wide })); await settle(); };
const poll = async (h) => { h.timers.filter((one) => !one.cleared && one.ms === 20000).slice(-1)[0].fn(); await settle(); };
const said = (doc) => doc.querySelector("[data-qa-said]").textContent;

test("wide: Open to answer opens its panel in place and asks for what he is asked, once, drawing it in the panel", async () => {
  const h = harness();
  const opener = card(h.doc, "ACM-46").querySelector("a.qa-btn[data-qa-card-open]");
  assert.equal(opener.textContent, "Open to answer");
  assert.ok(click(h.doc, opener).defaultPrevented);
  await settle();
  assert.ok(article(h.doc, "ACM-46").hasAttribute("data-qa-open-card"));
  assert.deepEqual(h.fetched, ["/view/asked?key=t-ACM-46"]);
  const asked = article(h.doc, "ACM-46").querySelectorAll("[data-qa-asked]");
  assert.equal(asked.length, 1);
  assert.match(asked[0].textContent, /Which of the two should this use\?/);
  assert.equal(h.doc.activeElement, article(h.doc, "ACM-46").querySelector("button[data-qa-card-close]"));
});

test("wide: Ask the team opens its panel and asks nothing", async () => {
  const h = harness();
  const opener = card(h.doc, "ACM-47").querySelector("a.qa-btn[data-qa-card-open]");
  assert.equal(opener.textContent, "Ask the team");
  click(h.doc, opener);
  await settle();
  assert.ok(article(h.doc, "ACM-47").hasAttribute("data-qa-open-card"));
  assert.deepEqual(h.fetched, []);
});

test("a fetch that fails or is refused leaves the panel as it is, its notes box there", async () => {
  for (const status of [404, 401, 502]) {
    const h = harness();
    h.answers.asked = () => ({ status, body: "<p>no</p>" });
    const before = article(h.doc, "ACM-46").querySelector("[data-qa-asked]").textContent;
    click(h.doc, card(h.doc, "ACM-46").querySelector("a[data-qa-card-open]"));
    await settle();
    assert.equal(article(h.doc, "ACM-46").querySelector("[data-qa-asked]").textContent, before, String(status));
    assert.ok(h.doc.getElementById("note-t-ACM-46"));
  }
});

test("the open panel is never drawn under him: a poll leaves it, and what he is asked is not asked again", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-46").querySelector("a[data-qa-card-open]"));
  await settle();
  h.doc.getElementById("note-t-ACM-46").value = "half an answer";
  for (let i = 0; i < 3; i += 1) await poll(h);
  assert.ok(article(h.doc, "ACM-46"));
  assert.equal(h.doc.getElementById("note-t-ACM-46").value, "half an answer");
  assert.equal(h.fetched.filter((url) => url.startsWith("/view/asked")).length, 1);
});

test("narrowed with the focus on a team card: to the one line of an Open to answer ticket, to the tab for Ask the team", async () => {
  const h = harness();
  card(h.doc, "ACM-46").querySelector("a[data-qa-card-open]").focus();
  await turn(h, false);
  assert.equal(h.doc.activeElement, article(h.doc, "ACM-46").querySelector(".qa-team-line a"));
  await turn(h, true);
  card(h.doc, "ACM-47").querySelector("a[data-qa-card-open]").focus();
  await turn(h, false);
  assert.equal(h.doc.activeElement.getAttribute("data-qa-tab"), "p-p1");
});

test("the stacked list says an Open to answer section that left, and never an Ask the team one", async () => {
  for (const options of [{ wide: false }, { html: FIX("lanes_team_page_framed.html") }]) {
    const h = harness(options);                                      // both team rounds go: ACM-46 answered, ACM-47 picked up
    await poll(h);
    assert.equal(article(h.doc, "ACM-46"), undefined);
    assert.equal(said(h.doc), "1 ticket left.");
  }
});

test("the bubble's window: the one line leads the whole tab to the full page's panel; nothing opens in the window", async () => {
  const h = harness({ html: FIX("lanes_team_page_framed.html") });
  const line = article(h.doc, "ACM-46").querySelector(".qa-team-line a");
  assert.equal(line.getAttribute("href"), "/?tab=p-p1&card=ACM-46");
  assert.equal(line.getAttribute("target"), "_top");
  assert.ok(!click(h.doc, line).defaultPrevented);
  assert.deepEqual(h.fetched, []);
});

// W-J21: a team round's section he is writing in stays in the stack, as its panel's content, with one line saying why it is there; it
// leaves once nothing typed is in it and the focus has gone. The same code in the window.
const runZero = async (h) => { h.timers.filter((one) => !one.cleared && one.ms === 0).forEach((one) => { one.cleared = true; one.fn(); }); await settle(); };
const writing = (h, id) => article(h.doc, id).hasAttribute("data-qa-writing");

test("narrowed while typing in a team panel: the section stays in the stack with the focus in its box and says why; widened, the panel is back", async () => {
  for (const id of ["ACM-46", "ACM-47"]) {
    const h = harness();
    click(h.doc, card(h.doc, id).querySelector("a.qa-btn[data-qa-card-open]"));
    await settle();
    const box = h.doc.getElementById("note-t-" + id);
    box.value = "typed";
    box.focus();
    await turn(h, false);
    assert.ok(writing(h, id), id);
    assert.equal(h.doc.activeElement, box, id);
    assert.equal(article(h.doc, id).querySelector(".qa-team-writing").textContent, "You were writing to the team about " + id + ".");
    await runZero(h);
    assert.ok(writing(h, id), id);                                   // still in it
    await turn(h, true);
    assert.ok(!writing(h, id), id);
    assert.ok(article(h.doc, id).hasAttribute("data-qa-open-card"), id);
    assert.equal(h.doc.getElementById("note-t-" + id).value, "typed", id);
  }
});

test("narrowed, a browser that took the focus from the hidden box first (Chromium) has it put back there, the section shown", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-47").querySelector("a.qa-btn[data-qa-card-open]"));
  await settle();
  const box = h.doc.getElementById("note-t-ACM-47");
  box.focus();                                                       // in the box, nothing typed yet: about to write
  h.media.matches = false;
  box.blur();                                                        // the panel hidden by the narrow layout, before the change is told
  h.media.listeners.forEach((fn) => fn({ matches: false }));
  await settle();
  assert.ok(writing(h, "ACM-47"));
  assert.equal(h.doc.activeElement, box);
  await runZero(h);
  assert.ok(writing(h, "ACM-47"));
});

test("narrowed with typed text in a closed team panel, the section stays in the stack; it leaves once the text is cleared and the focus gone", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-47").querySelector("a.qa-btn[data-qa-card-open]"));
  await settle();
  h.doc.getElementById("note-t-ACM-47").value = "typed";
  h.doc.dispatchEvent({ type: "keydown", key: "Escape", target: h.doc.body });       // closed: the text stays in its box
  await settle();
  await turn(h, false);
  assert.ok(writing(h, "ACM-47"));
  const box = h.doc.getElementById("note-t-ACM-47");
  box.focus();
  box.value = "";                                                    // cleared, the focus still in it: it stays
  await runZero(h);
  assert.ok(writing(h, "ACM-47"));
  h.doc.querySelector("a[data-qa-tab]").focus();                     // and the focus gone: it leaves
  await runZero(h);
  assert.ok(!writing(h, "ACM-47"));
});

test("a sentence the page put in a team section he wrote in keeps it in the stack while the focus is on it", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-46").querySelector("a.qa-btn[data-qa-card-open]"));
  await settle();
  const box = h.doc.getElementById("note-t-ACM-46");
  box.value = "typed";
  box.focus();
  await turn(h, false);
  box.value = "";                                                    // as after Save note: the box empty, the focus on the answer
  const answer = h.doc.createElement("p");
  answer.setAttribute("tabindex", "-1");
  article(h.doc, "ACM-46").appendChild(answer);
  answer.focus();
  await runZero(h);
  assert.ok(writing(h, "ACM-46"));
});

test("W-J21: the round of a section kept in the stack leaves under him: the section shown says so (W-J12's notice), once, with his text", async () => {
  for (const id of ["ACM-46", "ACM-47"]) {
    const h = harness();
    click(h.doc, card(h.doc, id).querySelector("a.qa-btn[data-qa-card-open]"));
    await settle();
    const box = h.doc.getElementById("note-t-" + id);
    box.value = "typed";
    box.focus();
    await turn(h, false);
    await poll(h);                                                   // both team rounds go on the board
    await poll(h);
    const mine = article(h.doc, id);
    assert.ok(writing(h, id), id);                                   // still shown: what he reads is the notice, in the section
    assert.equal(mine.querySelectorAll("[data-qa-gone-note]").length, 1, id);
    assert.match(mine.querySelector("[data-qa-gone-note]").textContent, /can no longer be sent a note from here: it has moved on the board/);
    assert.equal(mine.querySelectorAll(".qa-team-writing").length, 1, id);
    assert.equal(box.value, "typed", id);
    const other = id === "ACM-46" ? "ACM-47" : "ACM-46";             // the other round left too, and was never his: gone, not marked
    assert.equal(article(h.doc, other), undefined, id);
  }
});

test("W-J21: a section kept in the stack that is drawn again keeps its mark and has its line once; only the one he wrote in is marked", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-47").querySelector("a.qa-btn[data-qa-card-open]"));
  await settle();
  h.doc.getElementById("note-t-ACM-47").value = "typed";
  h.doc.dispatchEvent({ type: "keydown", key: "Escape", target: h.doc.body });       // closed: the text stays in its box
  await settle();
  await turn(h, false);
  assert.ok(writing(h, "ACM-47"));
  assert.ok(!writing(h, "ACM-46"));                                  // another ticket's section, never written in
  h.doc.getElementById("note-t-ACM-47").value = "";                  // as after Save note: the box empty, the focus on the answer
  const answer = h.doc.createElement("p");
  answer.className = "qa-result";
  answer.setAttribute("tabindex", "-1");
  const acts = article(h.doc, "ACM-47").querySelector(".qa-acts");
  acts.insertBefore(answer, acts.firstChild);
  answer.focus();
  const fresh = FIX("lanes_team_fragment.html");
  const at = fresh.indexOf('data-qa-unit="t-ACM-47"');
  const renamed = fresh.slice(0, at) + fresh.slice(at).replace(/data-qa-fp="[^"]+"/, 'data-qa-fp="aaaa.bbbb"').replace(/<bdi>Ticket 47<\/bdi>/g, "<bdi>Ticket 47 renamed</bdi>");
  assert.notEqual(renamed, fresh);
  h.answers.board = () => ({ status: 200, body: renamed });
  await poll(h);
  const mine = article(h.doc, "ACM-47");
  assert.match(mine.querySelector("h3").textContent, /Ticket 47 renamed/);          // drawn again
  assert.ok(writing(h, "ACM-47"));
  assert.equal(mine.querySelectorAll(".qa-team-writing").length, 1);
  assert.equal(mine.querySelector(".qa-team-writing").textContent, "You were writing to the team about ACM-47.");
  assert.ok(!writing(h, "ACM-46"));
});

test("W-J21: narrowed while a note of a team section is on its way, nothing typed and the focus gone: the section stays for the answer", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-47").querySelector("a.qa-btn[data-qa-card-open]"));
  await settle();
  const form = h.doc.getElementById("note-t-ACM-47").closest("form");
  const button = form.querySelectorAll("button").filter((one) => /Notify the team/.test(one.textContent))[0];
  const posts = h.win.fetch;
  h.win.fetch = (url, init) => (init && init.method === "POST" ? new Promise(() => {}) : posts(url, init));       // the board is slow
  h.doc.dispatchEvent({ type: "submit", target: form, submitter: button, preventDefault() {} });
  await settle();
  h.doc.activeElement.blur();
  await turn(h, false);
  assert.ok(writing(h, "ACM-47"));
  assert.ok(!writing(h, "ACM-46"));
});

test("narrowed with the focus in a team panel but nothing typed, nothing stays: the focus goes to the line, else the tab", async () => {
  for (const [id, back] of [["ACM-46", "line"], ["ACM-47", "tab"]]) {
    const h = harness();
    click(h.doc, card(h.doc, id).querySelector("a.qa-btn[data-qa-card-open]"));
    await settle();
    await turn(h, false);                                            // the focus was on the panel's Close
    assert.ok(!writing(h, id), id);
    if (back === "line") assert.equal(h.doc.activeElement, article(h.doc, id).querySelector(".qa-team-line a"), id);
    else assert.equal(h.doc.activeElement.getAttribute("data-qa-tab"), "p-p1", id);
  }
});

test("the stacked list says an Open to answer section that arrives, and never an Ask the team one; wide, the cards are said", async () => {
  for (const options of [{ wide: false }, { html: FIX("lanes_team_page_framed.html") }, {}]) {
    const h = harness(options);
    await poll(h);                                                   // both go
    h.answers.board = () => ({ status: 200, body: FIX("lanes_team_fragment.html") });
    await poll(h);                                                   // both come back
    assert.ok(article(h.doc, "ACM-46") && article(h.doc, "ACM-47"));
    assert.equal(said(h.doc), options.wide === false || options.html ? "1 ticket arrived." : "2 tickets changed.", JSON.stringify(Object.keys(options)));
  }
});

test("a team panel whose round left under him says what is true of a team note, and the service's answer is then the one sentence", async () => {
  for (const id of ["ACM-46", "ACM-47"]) {
    const h = harness();
    click(h.doc, card(h.doc, id).querySelector("a.qa-btn[data-qa-card-open]"));
    await settle();
    const box = h.doc.getElementById("note-t-" + id);
    box.value = "typed in the stale panel";
    box.focus();
    await poll(h);                                                   // the refresher drops the round while he types: no press
    const notes = () => article(h.doc, id).querySelectorAll("[data-qa-gone-note]");
    assert.equal(notes().length, 1, id);
    assert.equal(notes()[0].textContent, id + " can no longer be sent a note from here: it has moved on the board. What you typed is still in the box: "
      + "Save note or Notify the team keeps it as a draft, sends nothing, and says where the draft is shown.", id);
    assert.equal(box.value, "typed in the stale panel", id);
    if (id !== "ACM-47") continue;
    // He presses Notify the team: the service answers (nothing sent, the draft kept, where it is). That is the one sentence.
    h.answers.other = () => ({ status: 200, body: FIX("lanes_team_answer_left.html") });
    const form = box.closest("form");
    const button = form.querySelectorAll("button").filter((one) => /Notify the team/.test(one.textContent))[0];
    h.doc.dispatchEvent({ type: "submit", target: form, submitter: button, preventDefault() {} });
    await settle();
    assert.equal(notes().length, 0);
    const answers = h.doc.querySelectorAll(".qa-result").filter((one) => /is no longer a ticket the team is asked about here/.test(one.textContent));
    assert.equal(answers.length, 1);
    assert.match(answers[0].textContent, /kept as your draft, under Notes on tickets that are no longer waiting, in the Planning tab/);
    assert.doesNotMatch(h.doc.body.textContent, /can still send it to the ticket/);
  }
});
