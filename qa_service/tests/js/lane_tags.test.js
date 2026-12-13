/* W-J23: a lane's tags are its filter. The real view.js, run against the service's own page and fragments with the switch on
   (tests/js/fixtures/lanes_tags_*, drawn by test_lanes_fixtures.py) and, for the switch off, lanes_page.html, in a stand-in document
   (mini_dom.js). The address is a stand-in location that history.replaceState moves, as a browser's does. */
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const dom = require("./mini_dom.js");
const api = require("../../qa/static/view.js");

const FIX = (name) => fs.readFileSync(path.join(__dirname, "fixtures", name), "utf8");
const settle = async () => { for (let i = 0; i < 20; i += 1) await new Promise((resolve) => setImmediate(resolve)); };

function harness(options = {}) {
  const doc = dom.page(options.html || FIX("lanes_tags_page.html"));
  const fetched = [], replaced = [], timers = [], held = [];
  const media = { matches: true, listeners: [], addEventListener(type, fn) { this.listeners.push(fn); } };
  const answers = {
    version: () => ({ status: 200, body: JSON.stringify({ version: "moved", ages: 6000000, heard: "Heard.", board_ok: true, signed_in: true }) }),
    board: (url) => ({ status: 200, body: FIX(/fdr_qa_2/.test(url) ? "lanes_tags_fragment_two.html" : "lanes_tags_fragment_one.html") }),
  };
  const location = { pathname: "/", search: options.search || "?tab=p-p1", hash: "" };
  const win = {
    document: doc, location,
    history: { replaceState: (s, t, url) => { replaced.push(url); const at = url.indexOf("?"); location.search = at >= 0 ? url.slice(at).split("#")[0] : ""; } },
    DOMParser: dom.DOMParser, URLSearchParams,
    matchMedia: (query) => { media.query = query; return media; },
    setTimeout: (fn, ms) => { const one = { fn, ms, cleared: false }; timers.push(one); return one; },
    clearTimeout: (one) => { if (one) one.cleared = true; },
    scrollBy: () => {}, addEventListener: () => {},
    fetch: (url, init) => {
      fetched.push(url);
      const which = url.startsWith("/view/version") ? "version" : url.startsWith("/view/board") ? "board" : "other";
      const answer = answers[which] ? answers[which](url) : { status: 200, body: "" };
      const response = { ok: answer.status < 300, status: answer.status, redirected: false, url,
                         json: () => Promise.resolve(JSON.parse(answer.body)), text: () => Promise.resolve(answer.body) };
      if (options.hold && which === "board") return new Promise((resolve) => held.push(() => resolve(response)));      // answered when the test says
      return Promise.resolve(response);
    },
  };
  win.parent = win;
  api.start(win, doc);
  return { doc, win, fetched, replaced, timers, held, answers };
}

const card = (doc, id) => doc.querySelectorAll("li[data-qa-card]").filter((one) => one.getAttribute("data-qa-card") === "t-" + id)[0];
const article = (doc, id) => doc.querySelectorAll("article[data-qa-card-of]").filter((one) => one.getAttribute("data-qa-card-of") === "t-" + id)[0];
const button = (doc, which) => doc.querySelectorAll("button[data-qa-lane-tag]").filter((one) => one.getAttribute("data-qa-lane-tag") === which)[0];
const click = (doc, el) => { const event = { type: "click", target: el, button: 0 }; el.dispatchEvent(event); return event; };
const poll = async (h) => { h.timers.filter((one) => !one.cleared && one.ms === 20000).slice(-1)[0].fn(); await settle(); };
const said = (doc) => doc.querySelectorAll("[data-qa-lines] p, [data-qa-live]").map((one) => one.textContent).join(" ");

test("a page with no choice asks as before, with nothing of the filter in its asks", async () => {
  const h = harness();
  await poll(h);
  assert.ok(h.fetched.length >= 2, JSON.stringify(h.fetched));
  assert.ok(h.fetched.every((url) => !url.includes("tags")), JSON.stringify(h.fetched));
});

test("a button's click narrows its lane in place: the address, the board drawn again, the focus back on the button", async () => {
  const h = harness();
  const one = button(h.doc, "in_review fdr_qa_1");
  assert.equal(one.getAttribute("aria-pressed"), "false");
  assert.ok(!card(h.doc, "ACM-2").hasAttribute("hidden"));
  one.focus();
  const event = click(h.doc, one);
  assert.ok(event.defaultPrevented);                             // no page load
  await settle();
  assert.deepEqual(h.replaced, ["/?tab=p-p1&tags=in_review:fdr_qa_1"]);
  assert.deepEqual(h.fetched, ["/view/board?tab=p-p1&tags=in_review%3Afdr_qa_1"]);
  assert.ok(card(h.doc, "ACM-2").hasAttribute("hidden"));
  assert.ok(!card(h.doc, "ACM-1").hasAttribute("hidden"));
  const again = button(h.doc, "in_review fdr_qa_1");
  assert.notEqual(again, one);
  assert.equal(again.getAttribute("aria-pressed"), "true");
  assert.equal(h.doc.activeElement, again);
  assert.equal(h.doc.querySelectorAll("[data-qa-newer]").length, 0);          // drawn, not held back under him
  assert.doesNotMatch(said(h.doc), /ticket/);                                  // no card arrived, left or changed
});

test("a second button adds to the choice, and the poll then asks with it", async () => {
  const h = harness();
  click(h.doc, button(h.doc, "in_review fdr_qa_1"));
  await settle();
  click(h.doc, button(h.doc, "in_review fdr_qa_2"));
  await settle();
  assert.deepEqual(h.replaced.slice(-1), ["/?tab=p-p1&tags=in_review:fdr_qa_1,fdr_qa_2"]);
  assert.ok(!card(h.doc, "ACM-2").hasAttribute("hidden"));
  h.fetched.length = 0;
  await poll(h);
  assert.ok(h.fetched.includes("/view/version?tags=in_review%3Afdr_qa_1%2Cfdr_qa_2"), JSON.stringify(h.fetched));
  assert.ok(h.fetched.includes("/view/board?tab=p-p1&tags=in_review%3Afdr_qa_1%2Cfdr_qa_2"), JSON.stringify(h.fetched));
});

test("an open card's panel and what is typed in it stay through a click, and the address keeps the card", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  await settle();
  assert.deepEqual(h.replaced, ["/?tab=p-p1&card=ACM-1"]);
  h.doc.getElementById("note-t-ACM-1").value = "typed before the filter";
  click(h.doc, button(h.doc, "in_review fdr_qa_1"));
  await settle();
  assert.deepEqual(h.replaced.slice(-1), ["/?tab=p-p1&card=ACM-1&tags=in_review:fdr_qa_1"]);
  assert.ok(article(h.doc, "ACM-1").hasAttribute("data-qa-open-card"));
  assert.equal(h.doc.getElementById("note-t-ACM-1").value, "typed before the filter");
});

test("every address the page writes afterwards keeps the choice: a tab, a card opened and closed", async () => {
  const h = harness();
  click(h.doc, button(h.doc, "in_review fdr_qa_1"));
  await settle();
  const tab = h.doc.querySelectorAll("a[data-qa-tab]").filter((one) => one.getAttribute("data-qa-tab") === "planning")[0];
  click(h.doc, tab);
  assert.deepEqual(h.replaced.slice(-1), ["/?tab=planning&tags=in_review:fdr_qa_1"]);
  const back = h.doc.querySelectorAll("a[data-qa-tab]").filter((one) => one.getAttribute("data-qa-tab") === "p-p1")[0];
  click(h.doc, back);
  click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  assert.deepEqual(h.replaced.slice(-1), ["/?tab=p-p1&card=ACM-1&tags=in_review:fdr_qa_1"]);
  click(h.doc, article(h.doc, "ACM-1").querySelector("button[data-qa-card-close]"));
  assert.deepEqual(h.replaced.slice(-1), ["/?tab=p-p1&tags=in_review:fdr_qa_1"]);
});

test("switching the last one off takes the choice out of the address", async () => {
  const h = harness();
  click(h.doc, button(h.doc, "in_review fdr_qa_1"));
  await settle();
  h.answers.board = () => ({ status: 200, body: FIX("lanes_tags_fragment_none.html") });
  click(h.doc, button(h.doc, "in_review fdr_qa_1"));
  await settle();
  assert.deepEqual(h.replaced.slice(-1), ["/?tab=p-p1"]);
  assert.deepEqual(h.fetched.slice(-1), ["/view/board?tab=p-p1"]);
  assert.equal(button(h.doc, "in_review fdr_qa_1").getAttribute("aria-pressed"), "false");
});

test("a board drawn for an older choice that answers last is not drawn over the newer one", async () => {
  const h = harness({ hold: true });
  click(h.doc, button(h.doc, "in_review fdr_qa_1"));
  click(h.doc, button(h.doc, "in_review fdr_qa_2"));
  assert.equal(h.held.length, 2);
  h.held[1]();
  await settle();
  const drawn = h.doc.querySelectorAll("#qa-refresh")[0].getAttribute("data-qa-tags");
  assert.equal(drawn, "in_review:fdr_qa_1,fdr_qa_2");
  h.held[0]();
  await settle();
  assert.equal(button(h.doc, "in_review fdr_qa_2").getAttribute("aria-pressed"), "true");
  // The late answer is dropped whole: it is not kept as a newer board held back under him, and the choice the page asks and writes
  // its addresses with is still the newer one's.
  assert.equal(h.doc.querySelectorAll("[data-qa-newer]").length, 0);
  assert.equal(h.doc.querySelectorAll("#qa-refresh")[0].getAttribute("data-qa-tags"), drawn);
});

test("a click whose draw the service does not answer leaves the button his own control: no resting mark, the next poll asks with the choice", async () => {
  const h = harness();
  h.answers.board = () => ({ status: 500, body: "" });
  const one = button(h.doc, "in_review fdr_qa_1");
  one.focus();
  click(h.doc, one);
  await settle();
  assert.equal(button(h.doc, "in_review fdr_qa_1"), one);                   // not drawn again
  assert.ok(!one.hasAttribute("data-qa-rest"));
  h.fetched.length = 0;
  h.timers.filter((timer) => !timer.cleared).slice(-1)[0].fn();
  await settle();
  assert.ok(h.fetched.includes("/view/version?tags=in_review%3Afdr_qa_1"), JSON.stringify(h.fetched));
});

test("switch off: a page with no filter drawn writes its addresses as before, whatever the address holds", async () => {
  const h = harness({ html: FIX("lanes_page.html"), search: "?tab=p-p1&tags=in_review:fdr_qa_1" });
  assert.equal(h.doc.querySelectorAll("button[data-qa-lane-tag]").length, 0);
  const tab = h.doc.querySelectorAll("a[data-qa-tab]").filter((one) => one.getAttribute("data-qa-tab") === "planning")[0];
  click(h.doc, tab);
  assert.deepEqual(h.replaced, ["/?tab=planning"]);
  await poll(h);
  assert.ok(h.fetched.every((url) => !url.includes("tags")), JSON.stringify(h.fetched));
});

test("a tag that left the lane, drawn by the poll, leaves the choice: the next ask and the next address are without it", async () => {
  const h = harness();
  click(h.doc, button(h.doc, "in_review fdr_qa_1"));
  await settle();
  h.answers.board = () => ({ status: 200, body: FIX("lanes_tags_fragment_left.html") });
  await poll(h);
  assert.equal(h.doc.querySelectorAll("#qa-refresh")[0].getAttribute("data-qa-tags"), "");
  h.fetched.length = 0;
  h.answers.version = () => ({ status: 200, body: JSON.stringify({ version: "again", ages: 6000000, heard: "Heard.", board_ok: true, signed_in: true }) });
  await poll(h);
  assert.ok(h.fetched.length >= 1 && h.fetched.every((url) => !url.includes("tags")), JSON.stringify(h.fetched));
  const tab = h.doc.querySelectorAll("a[data-qa-tab]").filter((one) => one.getAttribute("data-qa-tab") === "planning")[0];
  click(h.doc, tab);
  assert.deepEqual(h.replaced.slice(-1), ["/?tab=planning"]);
});

test("after a click the button is his own control again: no resting mark is left on it", async () => {
  const h = harness();
  const one = button(h.doc, "in_review fdr_qa_1");
  one.focus();
  click(h.doc, one);
  await settle();
  assert.equal(h.doc.activeElement, button(h.doc, "in_review fdr_qa_1"));
  assert.equal(h.doc.querySelectorAll("button[data-qa-rest]").length, 0);
});

// A card the choice does not show is in the page, hidden (display: none): the focus cannot go to it, and is never sent there.
const inHiddenCard = (el) => Boolean(el && el.closest && el.closest("li[data-qa-card][hidden]"));

test("a card open and then filtered out keeps its panel and what is typed; closed, the focus goes to the board's head, not into the hidden card", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-2").querySelector("a[data-qa-card-open]"));
  await settle();
  h.doc.getElementById("note-t-ACM-2").value = "typed, then its card is filtered out";
  click(h.doc, button(h.doc, "in_review fdr_qa_1"));
  await settle();
  assert.ok(card(h.doc, "ACM-2").hasAttribute("hidden"));
  assert.ok(article(h.doc, "ACM-2").hasAttribute("data-qa-open-card"));               // the panel stays open
  assert.equal(h.doc.getElementById("note-t-ACM-2").value, "typed, then its card is filtered out");
  assert.deepEqual(h.replaced.slice(-1), ["/?tab=p-p1&card=ACM-2&tags=in_review:fdr_qa_1"]);
  click(h.doc, article(h.doc, "ACM-2").querySelector("button[data-qa-card-close]"));
  assert.ok(!article(h.doc, "ACM-2").hasAttribute("data-qa-open-card"));
  assert.equal(h.doc.getElementById("note-t-ACM-2").value, "typed, then its card is filtered out");
  assert.ok(!inHiddenCard(h.doc.activeElement));
  assert.ok(h.doc.activeElement.matches(".qa-board-count"), h.doc.activeElement.outerHTML.slice(0, 80));
});

test("the focus resting on a card that a draw hides goes to the board's head, as when its ticket left", async () => {
  const h = harness();
  const link = card(h.doc, "ACM-2").querySelector("a[data-qa-card-open]");
  link.setAttribute("data-qa-rest", "");                        // where the page rests the focus after a card's press (restOnCard)
  link.focus();
  await poll(h);                                                // the board drawn again, In Review narrowed to fdr_qa_1
  assert.ok(card(h.doc, "ACM-2").hasAttribute("hidden"));
  assert.ok(!inHiddenCard(h.doc.activeElement));
  assert.ok(h.doc.activeElement.matches(".qa-board-count"), String(h.doc.activeElement && h.doc.activeElement.outerHTML).slice(0, 80));
});

// A pointer's click, as a browser sends it: the pointer goes down on the element, then the click (the keyboard's has no pointerdown).
const pointerClick = (doc, el) => { el.dispatchEvent({ type: "pointerdown", target: el, button: 0 }); return click(doc, el); };

test("a pointer's click on a filter button never closes the open panel: the card stays in the address, the text typed stays", async () => {
  for (const which of ["in_review fdr_qa_1", "in_progress ~"]) {                 // the open card's lane, and another
    const h = harness();
    click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
    await settle();
    h.doc.getElementById("note-t-ACM-1").value = "typed before the filter";
    const event = pointerClick(h.doc, button(h.doc, which));
    assert.ok(event.defaultPrevented);
    await settle();
    assert.ok(article(h.doc, "ACM-1").hasAttribute("data-qa-open-card"), which);
    assert.match(h.replaced.slice(-1)[0], /^\/\?tab=p-p1&card=ACM-1&tags=/, which);
    assert.equal(h.doc.getElementById("note-t-ACM-1").value, "typed before the filter");
  }
});

test("any other pointer's click on the board outside the open panel still closes it", async () => {
  const h = harness();
  click(h.doc, card(h.doc, "ACM-1").querySelector("a[data-qa-card-open]"));
  await settle();
  pointerClick(h.doc, h.doc.querySelectorAll(".qa-lane-head h3")[0]);
  assert.ok(!article(h.doc, "ACM-1").hasAttribute("data-qa-open-card"));
});

test("two buttons clicked before the first is drawn: the second adds to the first's choice, which is not lost", async () => {
  const h = harness({ hold: true });
  click(h.doc, button(h.doc, "in_review fdr_qa_1"));
  click(h.doc, button(h.doc, "in_progress ~"));                    // drawn, still, as with no choice: its own value names it alone
  assert.deepEqual(h.replaced, ["/?tab=p-p1&tags=in_review:fdr_qa_1", "/?tab=p-p1&tags=in_review:fdr_qa_1;in_progress:~"]);
  assert.equal(h.fetched[1], "/view/board?tab=p-p1&tags=in_review%3Afdr_qa_1%3Bin_progress%3A~");
  click(h.doc, button(h.doc, "in_review fdr_qa_1"));               // and the same one again, still drawn off, switches it off
  assert.deepEqual(h.replaced.slice(-1), ["/?tab=p-p1&tags=in_progress:~"]);
});
