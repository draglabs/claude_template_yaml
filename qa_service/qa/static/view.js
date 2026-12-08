/* Inside the view. A press or a saved note replaces its own section and nothing else: the form is posted with
   fetch and the one section's HTML that comes back takes the old one's place, so the page does not navigate
   and does not scroll. Without script the same form posts normally and the service answers with a redirect back
   to the section. When the page is shown in the bubble's panel, it also tells the page when the view has drawn
   and when Escape is pressed, and hears the page's close. The page's origin is one of the project's dev origins,
   named by the service in the body's data-qa-origins; a message goes only to those and is believed only from
   those, and from the parent window. */
(function (root) {
  "use strict";
  var READY = "qa:ready", CLOSE = "qa:close";

  function parseOrigins(text) {
    return String(text || "").split(/\s+/).filter(Boolean);
  }

  function isClose(event, origins, parent) {
    return event.data === CLOSE && event.source === parent && origins.indexOf(event.origin) !== -1;
  }

  // The one named origin that is framing this page, when the browser says which (the ancestor
  // origins, else the referrer); the named origins all, when it does not. Never one that is not named.
  function targetOrigins(ancestor, referrer, origins) {
    var fromReferrer = null;
    try { fromReferrer = referrer ? new URL(referrer).origin : null; } catch (e) { fromReferrer = null; }
    var known = [ancestor, fromReferrer].filter(function (o) { return o && origins.indexOf(o) !== -1; });
    return known.length ? [known[0]] : origins;
  }

  // targetOrigin is always one named origin, never "*": a different parent never receives it.
  function post(parent, message, origins) {
    origins.forEach(function (origin) { parent.postMessage(message, origin); });
  }

  // The id of the one section an answer holds, or "" when the answer is not a section.
  function sectionId(html) {
    var found = /^\s*<div\b[^>]*\sid="([^"]+)"/.exec(String(html || ""));
    return found ? found[1] : "";
  }

  // The address and body of a form's post. The address is the attribute, never the `action` property: a form with
  // an input named action has that input there. The pressed button is added by hand, as a form that is posted by
  // script leaves it out; a button with a formaction sends the form to its own address.
  function requestFor(form, submitter, deps) {
    var data = new deps.FormData(form);
    if (submitter && submitter.name) data.append(submitter.name, submitter.value);
    var own = submitter && submitter.getAttribute ? submitter.getAttribute("formaction") : null;
    return { url: own || form.getAttribute("action"), body: new deps.URLSearchParams(data).toString() };
  }

  // What the note says is only what is known. A 403 is the gate or the presser rule answering before anything was done: nothing was sent.
  // With no answer at all, or one the page cannot read, the request may have gone through. The text he typed stays in its box in every case.
  var TYPED = "What you typed is still in the box; copy it before you reload the page";
  var NOTES = {
    refused: "You are signed out, or this form is out of date (or this person may not press here). NOTHING WAS SENT. " + TYPED
      + ", then sign in again and send it again.",
    none: "No answer came back (the connection failed or it took too long), so the request may have gone through. Nothing on this page was changed. "
      + TYPED + " or sign in again, then look at where things stand.",
    unreadable: "An answer came back that this page cannot read, so the request may have gone through. Nothing on this page was changed. "
      + TYPED + " or sign in again, then look at where things stand.",
    error: "The service answered with an error, so the request may have gone through. Nothing on this page was changed. "
      + TYPED + " or sign in again, then look at where things stand."
  };

  // A form with a request in flight: a second submit is ignored, so nothing is sent twice.
  var inFlight = new WeakSet();
  function markInFlight(form) { inFlight.add(form); }

  // Posts the form with fetch and puts the one section that comes back in the old one's place. The buttons are off
  // while the request is out. Whatever goes wrong, the form is not posted again (the press may have gone through) and
  // nothing typed is lost: the section says so, and for a refusal by sign-in offers the way back in, in a new tab.
  function submitInPlace(form, submitter, deps) {
    if (inFlight.has(form)) return undefined;
    var doc = deps.doc;
    var seen = 0;
    var failed = function (kind) {
      var section = form.closest(".qa-acts");
      if (!section) return;
      var note = doc.createElement("p");
      note.className = "qa-result";
      note.setAttribute("role", "alert");
      note.textContent = NOTES[kind];
      if (kind === "refused") {
        var link = doc.createElement("a");
        link.setAttribute("href", "/signin");
        link.setAttribute("target", "_blank");
        link.setAttribute("rel", "noopener");
        link.textContent = " Sign in again (opens in a new tab).";
        note.appendChild(link);
      }
      section.prepend(note);
    };
    var request = requestFor(form, submitter, deps);
    inFlight.add(form);
    var buttons = Array.prototype.slice.call(form.querySelectorAll("button"));
    buttons.forEach(function (one) { one.disabled = true; });
    var done = function () {
      inFlight.delete(form);
      buttons.forEach(function (one) { one.disabled = false; });
      if (deps.after) deps.after();          // a unit held back while this was in flight may be drawn now (W-H7)
    };
    return deps.fetch(request.url, {
      method: "POST", credentials: "same-origin", body: request.body,
      headers: { "Content-Type": "application/x-www-form-urlencoded", "X-Qa-Block": "1" }
    }).then(function (response) {
      seen = response.status;
      return response.text().then(function (html) {
        var id = response.ok ? sectionId(html) : "";
        var old = id ? doc.getElementById(id) : null;
        var fresh = old ? new deps.DOMParser().parseFromString(html, "text/html").body.firstElementChild : null;
        if (!fresh) return failed(seen === 403 ? "refused" : !response.ok ? "error" : "unreadable");
        // A note kept as a draft from the section of a ticket that has left is said in that section (W-H7 fix 3).
        if (deps.elsewhere && deps.elsewhere(form, fresh)) return undefined;
        var imported = doc.importNode(fresh, true);
        old.replaceWith(imported);
        if (deps.watch && imported.hasAttribute && imported.hasAttribute("data-qa-pending")) deps.watch();
        // Focus goes to what the press said, so a keyboard or screen-reader user is not dropped at the top of the page.
        var target = imported.querySelector(".qa-result") || imported;
        target.setAttribute("tabindex", "-1");
        target.focus({ preventScroll: true });
      });
    }).catch(function () { failed(seen === 403 ? "refused" : seen ? "unreadable" : "none"); }).then(done, done);
  }

  // Where a pressed ticket is arrives late: the page is drawn at once, saying that it is being read, and a section marked
  // data-qa-pending is asked for again a few seconds later, that section alone (no full page, so no board refresh). It
  // is replaced by what the service then says, unless he has the focus in it or any box in it holds text that is not
  // what it started with: nothing he typed is ever discarded. A small, fixed number of tries, then it is left for the
  // next page load.
  var PENDING_DELAYS_MS = [4000, 12000, 30000];
  // A section that holds a press the board did not answer (data-qa-pending="held") is settled by the service reading that one
  // ticket, so it is asked for on a longer schedule: the first ask after 5 seconds, then every 10, thirty asks in all (5 minutes).
  // The service gives the button back two minutes after it stopped waiting for the update, which is inside that. It stops sooner, as
  // soon as the section is no longer held (settled, or the button is back); after the last ask it is left for the next page load.
  var HELD_DELAYS_MS = [5000].concat(new Array(29).fill(10000));

  // A try run of the harness may draw shorter watches on the page's body (data-qa-watch, JSON of pending_ms and held_ms); a page
  // without it, which is every page a project serves, keeps the two schedules above.
  function watchDelays(body) {
    var raw = body && body.getAttribute ? body.getAttribute("data-qa-watch") : null;
    var given = raw ? JSON.parse(raw) : {};
    return { pending: given.pending_ms || PENDING_DELAYS_MS, held: given.held_ms || HELD_DELAYS_MS };
  }

  function isHeld(section) {
    return Boolean(section.getAttribute) && section.getAttribute("data-qa-pending") === "held";
  }

  function pendingSections(doc) {
    return Array.prototype.slice.call(doc.querySelectorAll("[data-qa-pending]"));
  }

  // Whether a section holds a change he made: a box whose value differs from its initial value, or a ticked box that was not.
  function hasTypedText(section) {
    return Array.prototype.slice.call(section.querySelectorAll("textarea, input")).some(function (one) {
      return one.type === "checkbox" || one.type === "radio" ? one.checked !== one.defaultChecked : one.value !== one.defaultValue;
    });
  }

  // Whether the person is in the middle of something in a section, so that it must not be replaced under him: there is text in its
  // notes box (or a box he changed), a press or a note of that section is in flight, or one of its openers (<details>) is open.
  // Where focus sits is not one of them: after a press the focus is on the result sentence, and that must not stop the page from
  // settling. The section's ticket (its <article>) holds the openers. Nothing here is about held presses: the whole-view refresh
  // uses it too. A section skipped because he is busy is tried again at the next ask; nothing he typed is touched.
  // With `options.focus` (the whole-view refresh, W-H7), a notes box that has focus counts too, with or without text in it: he is
  // about to write there. The held poll does not ask for it, so its rule stays W-H4's.
  function busy(section, options) {
    var whole = (section.closest && section.closest("article")) || section;
    var flying = Array.prototype.slice.call(section.querySelectorAll("form")).some(function (form) { return inFlight.has(form); });
    var doc = section.ownerDocument;
    var active = options && options.focus && doc ? doc.activeElement : null;
    var writing = Boolean(active && active.tagName === "TEXTAREA" && section.contains && section.contains(active));
    return hasTypedText(section) || flying || writing || Array.prototype.slice.call(whole.querySelectorAll("details[open]")).length > 0;
  }

  // A line in a held section that says what the page is doing about it, replacing the one it said before.
  var WATCHING = "This page is asking the board again by itself.";
  var STOPPED = "This page has stopped asking the board; reload it to ask again.";
  // With the view keeping itself current (W-H7 fix 4), the page does not stop: its poll draws how the press ended.
  var HELD_POLLED = "This page no longer asks the board about this press by itself; it keeps looking for changes, and will show here how the press ended.";
  // Not in front, the page asks nothing (W-H7 fix 5), and the held line says so in the head's voice.
  var HELD_HIDDEN = "This page has stopped asking the board about this press while it is not in front, and will ask again when it is.";
  var HELD_POLLED_HIDDEN = "This page has stopped looking for changes while it is not in front; when it is, it looks again and will show here how the press ended.";
  // The held press's own sentence (_acts.html), hidden while the page asks by itself: one voice per state (W-H7 fix 5).
  var RELOAD = "Reload this page to ask the board again.";
  function watchLine(section, doc, text) {
    if (!doc.createElement || !section.appendChild) return;
    var old = section.querySelector ? section.querySelector(".qa-watch") : null;
    if (old && old.remove) old.remove();
    var line = doc.createElement("p");
    line.className = "qa-watch";
    line.textContent = text;
    section.appendChild(line);
  }

  // The held presses' "Reload this page..." sentence: hidden while the page asks by itself (`quiet`), shown again when it stops. It is
  // put in a span of its own once per block, the words around it left as they are.
  function quietReload(doc, quiet) {
    if (quiet) Array.prototype.slice.call(doc.querySelectorAll('[data-qa-pending="held"]')).forEach(function (section) { markReload(section, doc); });
    Array.prototype.slice.call(doc.querySelectorAll("[data-qa-reload]")).forEach(function (one) { if (one.hidden !== quiet) one.hidden = quiet; });
  }

  function markReload(section, doc) {
    if (section.querySelector("[data-qa-reload]")) return;
    var found = textHolding(section, RELOAD);
    if (!found) return;
    var at = found.data.indexOf(RELOAD);
    var span = doc.createElement("span");
    span.setAttribute("data-qa-reload", "");
    span.hidden = true;
    span.appendChild(doc.createTextNode(RELOAD));
    found.parentNode.insertBefore(doc.createTextNode(found.data.slice(0, at)), found);
    found.parentNode.insertBefore(span, found);
    found.data = found.data.slice(at + RELOAD.length);
  }

  function textHolding(node, words) {
    var children = Array.prototype.slice.call(node.childNodes);
    for (var i = 0; i < children.length; i += 1) {
      var one = children[i];
      if (one.nodeType === 3 && one.data.indexOf(words) !== -1) return one;
      var inner = one.nodeType === 1 ? textHolding(one, words) : null;
      if (inner) return inner;
    }
    return null;
  }

  // Asks for each pending section and swaps in its new HTML; the number still pending afterwards.
  function refreshPressed(deps) {
    var doc = deps.doc;
    var waiting = pendingSections(doc).filter(deps.only || function () { return true; });     // `only`: one section (W-H7 fix 4)
    if (!waiting.length) return Promise.resolve(0);
    return Promise.all(waiting.map(function (old) {
      var key = String(old.id).replace(/^acts-/, "");
      return deps.fetch(deps.sectionUrl(key, isHeld(old)), { method: "GET", credentials: "same-origin" }).then(function (response) {
        if (!response.ok) return 1;
        return response.text().then(function (html) {
          var fresh = sectionId(html) === old.id ? new deps.DOMParser().parseFromString(html, "text/html").body.firstElementChild : null;
          if (!fresh) return 1;
          if (busy(old)) return 1;
          // Where focus was before the swap: in the replaced section, or nowhere (the page itself), it goes to the new result
          // sentence, so how it ended is heard; in a field, button or link of any other section it is left where he put it.
          var active = doc.activeElement;
          var follow = !active || active === doc.body || (old.contains && old.contains(active));
          var imported = doc.importNode(fresh, true);
          old.replaceWith(imported);
          var said = follow && imported.querySelector ? imported.querySelector(".qa-result") : null;
          if (said && said.focus) { said.setAttribute("tabindex", "-1"); said.focus({ preventScroll: true }); }
          return imported.hasAttribute("data-qa-pending") ? 1 : 0;
        });
      }).catch(function () { return 1; });
    })).then(function (counts) {
      return counts.reduce(function (sum, one) { return sum + one; }, 0);
    });
  }

  // One try after each delay while something is pending; `later` is setTimeout, passed in. `done` is called when the
  // watch has run its course. `alive` says whether this watch is still the latest: a newer one stops it. While any pending
  // section is a held press, `heldDelays` is the schedule (when given); otherwise `delays`. Each schedule counts its own tries.
  function watchPressed(deps, delays, later, done, alive, heldDelays) {
    var step = function (index, heldIndex) {
      if (alive && !alive()) return;
      var waiting = pendingSections(deps.doc);
      var held = Boolean(heldDelays) && waiting.some(isHeld);
      var list = held ? heldDelays : delays;
      var at = held ? heldIndex : index;
      if (at >= list.length || !waiting.length) {
        if (held) waiting.filter(isHeld).forEach(function (one) { watchLine(one, deps.doc, deps.words ? deps.words(false) : STOPPED); });
        if (done) done();
        return;
      }
      if (held) waiting.filter(isHeld).forEach(function (one) { watchLine(one, deps.doc, deps.words ? deps.words(true) : WATCHING); });
      later(function () {
        if (alive && !alive()) return;
        refreshPressed(deps).then(function (left) {
          if (!left) step(delays.length, heldDelays ? heldDelays.length : 0);
          else if (held) step(index, heldIndex + 1);
          else step(index + 1, heldIndex);
        });
      }, list[at]);
    };
    step(0, 0);
  }

  // The tabs are plain links: followed, they open the page on that tab. Every tab's panel is already in the page, so with script
  // a click only shows one panel and hides the others, and puts the tab in the address: no request is made, the board is not read
  // again, and a note typed in another tab's box stays where it is. Ids are compared as text, never put into a selector.
  function panelsOf(doc) { return Array.prototype.slice.call(doc.querySelectorAll("[data-qa-panel]")); }
  function linksOf(doc) { return Array.prototype.slice.call(doc.querySelectorAll("a[data-qa-tab]")); }

  // Shows the panel of the tab with this id; false (and nothing changed) when the page has no such tab.
  function showTab(doc, id) {
    var panels = panelsOf(doc);
    if (!panels.some(function (one) { return one.getAttribute("data-qa-panel") === id; })) return false;
    panels.forEach(function (one) {
      if (one.getAttribute("data-qa-panel") === id) one.removeAttribute("hidden"); else one.setAttribute("hidden", "");
    });
    // A form outside the panels (Run it again) posts the tab that is showing, so the redirect after it comes back to this one.
    Array.prototype.slice.call(doc.querySelectorAll("input[data-qa-tab-field]")).forEach(function (one) { one.value = id; });
    linksOf(doc).forEach(function (one) {
      if (one.getAttribute("data-qa-tab") === id) one.setAttribute("aria-current", "page"); else one.removeAttribute("aria-current");
    });
    return true;
  }

  // A plain click on a tab link. Returns whether it was handled (and so the link is not followed).
  function tabClick(event, doc, history) {
    var link = event.target && event.target.closest ? event.target.closest("a[data-qa-tab]") : null;
    if (!link || event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return false;
    if (!history || !history.replaceState || !showTab(doc, link.getAttribute("data-qa-tab"))) return false;
    event.preventDefault();
    history.replaceState(null, "", link.getAttribute("href"));
    return true;
  }

  // --- W-H7: the open view keeps itself current (the `self-refresh` switch; with it off the page has no #qa-refresh and none of this runs) ---
  // While the page is in front it asks the service for the view's version, on the period the service names in #qa-refresh. When the
  // version moved it fetches the board part of the view (/view/board: the service's own rendering, never one of this script's) and
  // draws what differs, in place. Each unit ([data-qa-unit]: a ticket's article, the New Ticket box, the notes on tickets no longer
  // waiting) and its block of notes and buttons carry a print, "<without ages>.<whole>": the first half moving is a change, the second
  // alone only an age. A unit he is in (busy, with a focused notes box counting, or holding the focus) is never drawn under him: it is
  // marked, and drawn when he leaves it or asks. A block that holds a press the board did not answer is left to the held watch.

  var SHOW_NEWER = "Show the newer state";
  var NEWER = "This ticket has changed since you began here. It is not drawn again while you are writing or reading in it; it will be "
    + "when you leave it, or now:";
  var GONE = " is no longer waiting for you. What you typed is still in the box: Save note keeps it as a draft, shown under \"Notes on "
    + "tickets that are no longer waiting\" beside the New Ticket box, from where Notify the team can still send it to the ticket.";
  var KEPT = "The newer state of this ticket has no box to put what you typed back in, so it is here: copy it before you reload.";
  var SIGNED_OUT = "You have been signed out, so this page has stopped looking for changes. What you typed is still on this page. Sign in "
    + "again in the new tab the link opens; the forms on this page will not send after that, so copy what you typed into the view there.";
  var SWITCHED_OFF = "This page no longer looks for changes by itself: reload it to see the latest.";
  // While the page does not ask (signed out, the switch off, the service not answering, the page not in front), no line says how long
  // ago the board was heard from or read: each such line says, without a clock, that what is shown may be old (W-H7 fix 3).
  var STOPPED_SIGNED_OUT = "This page stopped looking for changes when you were signed out, so what it shows may be old.";
  // Hidden it does not ask, and says only that; "asking again" is said from coming back until the first answer (W-H7 fix 4).
  var STOPPED_HIDDEN = "This page has stopped looking for changes while it is not in front, so what it shows may be old.";
  var ASKING_AGAIN = "This page stopped looking for changes while it was not in front and is asking again, so what it shows may be old until it hears back.";
  var READ_STOPPED = "Read when this page last heard from this service; it may be old.";
  var AS_OF_STOPPED = ", as of when this page last heard from this service.";
  var SHOW_ORPHANS = "Show Notes on tickets that are no longer waiting";
  var NOTE_IS_KEPT = "The note is kept under Notes on tickets that are no longer waiting, on the %s tab.";
  var NO_SERVICE = "This page could not reach this service just now, so what it shows may be out of date. It will ask again in %s seconds.";
  // Said once in the live line when a state begins, and once when it ends (W-H7 fix 1): the line under the heading shows it meanwhile.
  var SERVICE_LOST = "This page cannot reach this service just now. It keeps trying, and will say when it can again.";
  var SERVICE_BACK = "This page reaches this service again.";
  var BOARD_LOST = "The board has stopped answering. This page keeps asking, and will say when it answers again.";
  var BOARD_BACK = "The board is answering again.";
  // The held line: what is held back now, never a past claim.
  var HELD_ONE = "1 ticket is held back while you are in it: it is drawn when you leave it, or by its Show the newer state button.";
  var HELD_MANY = "%s tickets are held back while you are in them: each is drawn when you leave it, or by its Show the newer state button.";

  // The wait before the next ask: the period after a good answer, else twice the last wait, up to the ceiling.
  function nextDelay(delay, config, ok) {
    return ok ? config.poll_ms : Math.min(Math.max(delay, config.poll_ms) * 2, config.ceiling_ms);
  }

  function list(nodes) { return Array.prototype.slice.call(nodes); }
  function printOf(el) {
    var halves = String((el && el.getAttribute("data-qa-fp")) || "").split(".");
    return { stable: halves[0] || "", whole: halves[1] || halves[0] || "" };
  }
  function keyOf(unit) { return unit.getAttribute("data-qa-unit"); }
  function actsOf(unit) { return unit.matches(".qa-acts") ? unit : unit.querySelector(".qa-acts"); }
  function unitsIn(panel) { return list(panel.children).filter(function (one) { return one.hasAttribute("data-qa-unit"); }); }
  function markOf(unit) { return list(unit.children).filter(function (one) { return one.hasAttribute("data-qa-newer"); })[0] || null; }
  function removeMark(unit) { var mark = markOf(unit); if (mark) mark.remove(); }
  function insertAfter(parent, node, after) { parent.insertBefore(node, after ? after.nextSibling : parent.firstChild); }
  function heldPress(acts) { return Boolean(acts) && acts.getAttribute("data-qa-pending") === "held"; }

  // Whether he is in this unit: busy in its block (text, a focused notes box, something in flight, an opener open), or the focus is
  // anywhere in it (a link, a button, an open opener's summary): drawing it again would drop that focus. Focus resting on a result
  // sentence, or on the block itself, where a press or a note puts it, is not doing something (W-H4's rule): the unit is drawn, and the
  // focus is put on the same sentence in the block drawn (drawUnit). Nor is focus on the summary of a closed opener (W-H7 fix 4): closing
  // it releases the unit, and the focus is put on the same summary in the unit drawn (drawUnit). `strict`, where a unit would go rather
  // than be drawn again (one that left or moved tabs, the Archive's): it still holds, so the focus is not dropped.
  function holdsHim(unit, doc, strict) {
    var acts = actsOf(unit);
    var active = doc.activeElement;
    // A section of a ticket that left, now saying where its note was kept: kept while he is anywhere in it, sentence included.
    if (unit.hasAttribute("data-qa-saved")) return Boolean(active && active !== doc.body && unit.contains(active));
    var resting = Boolean(active && (active === acts || (active.matches && active.matches(".qa-result")) || (!strict && closedSummary(active))));
    return Boolean(acts && busy(acts, { focus: true })) || Boolean(active && active !== doc.body && !resting && unit.contains(active));
  }

  function closedSummary(el) {
    var opener = el.tagName === "SUMMARY" ? el.parentNode : null;
    return Boolean(opener && opener.tagName === "DETAILS" && !opener.open);
  }

  // Where the focus is among a unit's summaries (-1: on none), so that the same one gets it back in the unit drawn.
  function summaryAt(unit, doc) {
    var active = doc.activeElement;
    return active && active.tagName === "SUMMARY" ? list(unit.querySelectorAll("summary")).indexOf(active) : -1;
  }

  // How many units are held back now (marked with a newer state, not a ticket that left).
  function heldCount(doc) {
    return list(doc.querySelectorAll("[data-qa-show-newer]")).length;
  }

  function mark(unit, doc, words, button) {
    removeMark(unit);
    var note = doc.createElement("p");
    note.className = "qa-newer qa-problem";
    note.setAttribute("data-qa-newer", "");
    note.textContent = words;
    if (button) {
      var show = doc.createElement("button");
      show.setAttribute("type", "button");
      show.className = "qa-btn";
      show.setAttribute("data-qa-show-newer", keyOf(unit));
      show.textContent = SHOW_NEWER;
      note.appendChild(doc.createTextNode(" "));
      note.appendChild(show);
    }
    unit.insertBefore(note, unit.firstChild);
  }

  function markGone(unit, doc) {
    var named = unit.querySelector("h3 a");
    unit.setAttribute("data-qa-gone", "");
    mark(unit, doc, (named ? named.textContent : "This ticket") + GONE, false);
  }

  // A sentence a press or a note came back with is said once: when its block is drawn again, it stays, and focus resting on it stays on it.
  function keepSentences(oldActs, freshActs, doc) {
    var active = doc.activeElement;
    var resting = Boolean(active && oldActs.contains(active) && active.matches && active.matches(".qa-result"));
    if (!freshActs.querySelector(".qa-result")) {
      list(oldActs.children).filter(function (one) { return one.matches(".qa-result"); }).reverse().forEach(function (one) {
        freshActs.insertBefore(doc.importNode(one, true), freshActs.firstChild);
      });
    }
    return resting;
  }

  function restFocus(block, resting) {
    var sentence = resting ? block.querySelector(".qa-result") : null;
    if (sentence) { sentence.setAttribute("tabindex", "-1"); sentence.focus({ preventScroll: true }); }
  }

  // A held press the fresh copy has settled, after the held watch has run out (W-H7 fix 4): the section is asked for as the held watch
  // asks (/section?held=1), which settles it and gives the words of how it ended once. Not drawn then (he is in it, or no answer): the
  // next ask draws afresh and tries again.
  function settleIfOver(oldActs, freshActs, keepBlock, ctx) {
    if (keepBlock || !heldPress(oldActs) || !freshActs || heldPress(freshActs) || !ctx.held || !ctx.held.over()) return;
    if (printOf(oldActs).whole === printOf(freshActs).whole) return;
    var id = oldActs.getAttribute("id");
    if (ctx.settling[id]) return;
    ctx.settling[id] = true;
    ctx.held.settle(id).then(function (left) { delete ctx.settling[id]; if (left) ctx.stale = true; });
  }

  function placed(el, ctx) {
    if (el.hasAttribute("data-qa-pending") || el.querySelector("[data-qa-pending]")) ctx.pending = true;
  }

  // Draws one unit again from its fresh copy: its head around its block (the block stays where it is when only the head changed, so
  // focus in it is kept), and its block when the block changed, unless that holds a held press. The unit in the page afterwards.
  // `keepBlock`: the block was drawn afresh by a press or a note since the newer copy was taken, so the block stays as it is.
  function drawUnit(old, fresh, doc, ctx, keepBlock) {
    var at = summaryAt(old, doc);
    var was = at >= 0 ? doc.activeElement : null;
    var now = drawUnitAgain(old, fresh, doc, ctx, keepBlock);
    if (!was || doc.contains(was)) return now;
    var summary = list(now.querySelectorAll("summary"))[at] || null;
    if (summary) { summary.focus({ preventScroll: true }); ctx.moved = { from: was, to: summary }; }
    return now;
  }

  function drawUnitAgain(old, fresh, doc, ctx, keepBlock) {
    var oldActs = actsOf(old), freshActs = actsOf(fresh);
    settleIfOver(oldActs, freshActs, keepBlock, ctx);
    var blockChanged = !keepBlock && Boolean(oldActs && freshActs) && printOf(oldActs).whole !== printOf(freshActs).whole;
    if (old === oldActs) {
      if (!blockChanged || heldPress(oldActs)) return old;
      var whole = doc.importNode(fresh, true);
      var restingWhole = keepSentences(old, whole, doc);
      old.replaceWith(whole);
      restFocus(whole, restingWhole);
      placed(whole, ctx);
      return whole;
    }
    if (printOf(old).whole !== printOf(fresh).whole || markOf(old)) {
      list(old.childNodes).forEach(function (child) { if (child !== oldActs) old.removeChild(child); });
      var head = doc.importNode(fresh, true);
      var headActs = actsOf(head);
      var before = true;
      list(head.childNodes).forEach(function (child) {
        if (child === headActs) { before = false; return; }
        if (before && oldActs) old.insertBefore(child, oldActs); else old.appendChild(child);
      });
      ["class", "data-qa-fp"].forEach(function (name) { old.setAttribute(name, fresh.getAttribute(name) || ""); });
    }
    if (blockChanged && !heldPress(oldActs)) {
      var block = doc.importNode(freshActs, true);
      var resting = keepSentences(oldActs, block, doc);
      oldActs.replaceWith(block);
      restFocus(block, resting);
      placed(block, ctx);
    }
    return old;
  }

  // A unit the page has, against its fresh copy. Unchanged: left alone. Changed and he is in it: marked, and its newer copy kept for
  // when he leaves (only an age changed: left as it is, and not marked). Otherwise drawn again.
  function updateUnit(old, fresh, doc, ctx, result) {
    var key = keyOf(old);
    var oldActs = actsOf(old), freshActs = actsOf(fresh);
    var block = Boolean(oldActs && freshActs);
    var gone = old.hasAttribute("data-qa-gone");
    var changed = gone || printOf(old).stable !== printOf(fresh).stable || (block && printOf(oldActs).stable !== printOf(freshActs).stable);
    var aged = printOf(old).whole !== printOf(fresh).whole || (block && printOf(oldActs).whole !== printOf(freshActs).whole);
    old.removeAttribute("data-qa-gone");
    if (!changed && !aged) {
      delete ctx.newer[key];
      removeMark(old);
      return old;
    }
    if (holdsHim(old, doc)) {
      if (changed) {
        if (!ctx.newer[key] || gone) result.held += 1;
        if (!(key in ctx.markedActs) && oldActs) ctx.markedActs[key] = printOf(oldActs).whole;
        ctx.newer[key] = fresh;
        mark(old, doc, NEWER, true);
      }
      return old;
    }
    if (changed) result.changed += 1;
    delete ctx.newer[key];
    removeMark(old);
    return drawUnit(old, fresh, doc, ctx);
  }

  // One tab's panel against its fresh copy (or an empty one, for a tab that has gone). How many units were kept only because he is in
  // them. A unit is matched by its key; one that is new is put where the fresh copy has it; what is not a unit is the fresh copy's.
  function drawPanel(old, fresh, doc, ctx, result, everywhere) {
    var mine = {};
    unitsIn(old).forEach(function (one) { mine[keyOf(one)] = one; });
    var others = list(old.children).filter(function (one) { return !one.hasAttribute("data-qa-unit"); });
    var cursor = null, seen = {};
    list(fresh ? fresh.children : []).forEach(function (one) {
      var key = one.hasAttribute("data-qa-unit") ? keyOf(one) : null;
      var at;
      if (key !== null && mine[key]) {
        seen[key] = true;
        at = updateUnit(mine[key], one, doc, ctx, result);
      } else if (key !== null && ctx.page[key] && holdsHim(ctx.page[key], doc, true)) {
        return;                       // the ticket moved tabs while he is in it: it stays where he is until he leaves it
      } else {
        at = doc.importNode(one, true);
        insertAfter(old, at, cursor);
        if (key !== null && !ctx.page[key]) result.arrived += 1;
        placed(at, ctx);
      }
      cursor = at;
    });
    others.forEach(function (one) { one.remove(); });
    var kept = 0;
    Object.keys(mine).forEach(function (key) {
      if (seen[key]) return;
      var one = mine[key];
      var moved = Boolean(everywhere[key]);
      if (!holdsHim(one, doc, true)) { one.remove(); delete ctx.newer[key]; if (!moved && !one.hasAttribute("data-qa-gone")) result.left += 1; return; }
      kept += 1;
      if (moved) { ctx.newer[key] = everywhere[key]; mark(one, doc, NEWER, true); return; }
      if (!one.hasAttribute("data-qa-gone")) { result.left += 1; markGone(one, doc); }
    });
    return kept;
  }

  function tabLabel(doc, id) {
    var link = linksOf(doc).filter(function (one) { return one.getAttribute("data-qa-tab") === id; })[0];
    return link ? String(link.childNodes[0] ? link.childNodes[0].textContent : link.textContent).trim() : "";
  }

  function currentTab(doc) {
    var link = linksOf(doc).filter(function (one) { return one.getAttribute("aria-current") === "page"; })[0];
    return link ? link.getAttribute("data-qa-tab") : "";
  }

  // The tab row against the fresh one: a tab kept keeps its link (and the focus, if it has it), with the fresh label and count; a new
  // tab is put where the fresh row has it; a tab that has gone goes, unless its panel was kept for him.
  function drawTabs(doc, fragment, keep) {
    var row = doc.querySelector("nav.qa-tabs ul"), freshRow = fragment.querySelector("nav.qa-tabs ul");
    if (!row || !freshRow) return;
    var mine = {};
    list(row.children).forEach(function (item) { var link = item.querySelector("a[data-qa-tab]"); if (link) mine[link.getAttribute("data-qa-tab")] = item; });
    var cursor = null, seen = {};
    list(freshRow.children).forEach(function (item) {
      var freshLink = item.querySelector("a[data-qa-tab]");
      if (!freshLink) return;
      var id = freshLink.getAttribute("data-qa-tab");
      seen[id] = true;
      if (mine[id]) {
        var link = mine[id].querySelector("a[data-qa-tab]");
        link.setAttribute("href", freshLink.getAttribute("href"));
        list(link.childNodes).forEach(function (child) { link.removeChild(child); });
        list(doc.importNode(freshLink, true).childNodes).forEach(function (child) { link.appendChild(child); });
        cursor = mine[id];
      } else {
        var made = doc.importNode(item, true);
        insertAfter(row, made, cursor);
        cursor = made;
      }
    });
    Object.keys(mine).forEach(function (id) { if (!seen[id] && !keep[id]) mine[id].remove(); });
  }

  // Keeps what is in view where it was: the focused element, else the first unit showing, is measured before and after.
  function anchorOf(doc) {
    var active = doc.activeElement;
    var candidates = (active && active !== doc.body ? [active] : []).concat(list(doc.querySelectorAll("[data-qa-unit]"))
      .filter(function (one) { return !one.closest("[hidden]"); }));
    for (var i = 0; i < candidates.length; i += 1) {
      var box = candidates[i].getBoundingClientRect ? candidates[i].getBoundingClientRect() : null;
      if (box && box.bottom > 0) return { el: candidates[i], top: box.top };
    }
    return null;
  }

  // Draws the fresh board part (`fragment`, the parsed [data-qa-fragment]) into the page. What changed, for the one announcement.
  function drawBoard(doc, fragment, ctx, win) {
    var result = { arrived: 0, left: 0, changed: 0, held: 0, landed: "" };
    ctx.pending = false;
    ctx.page = {};
    list(doc.querySelectorAll("[data-qa-unit]")).forEach(function (one) { ctx.page[keyOf(one)] = one; });
    var everywhere = {};
    list(fragment.querySelectorAll("[data-qa-unit]")).forEach(function (one) { everywhere[keyOf(one)] = one; });
    var anchor = anchorOf(doc);
    var current = currentTab(doc);
    var wasNamed = tabLabel(doc, current);
    var head = doc.querySelector("[data-qa-board-head]"), freshHead = fragment.querySelector("[data-qa-board-head]");
    if (head && freshHead) head.replaceWith(doc.importNode(freshHead, true));
    var mine = {};
    panelsOf(doc).forEach(function (one) { mine[one.getAttribute("data-qa-panel")] = one; });
    var last = panelsOf(doc).slice(-1)[0] || null;
    var keep = {}, exists = {};
    list(fragment.querySelectorAll("[data-qa-panel]")).forEach(function (fresh) {
      var id = fresh.getAttribute("data-qa-panel");
      exists[id] = true;
      if (mine[id]) {
        drawPanel(mine[id], fresh, doc, ctx, result, everywhere);
        mine[id].setAttribute("id", fresh.getAttribute("id"));
        last = mine[id];
        return;
      }
      var made = doc.importNode(fresh, true);
      if (id === current) made.removeAttribute("hidden"); else made.setAttribute("hidden", "");
      if (last) insertAfter(last.parentNode, made, last);
      unitsIn(made).forEach(function (one) { if (!ctx.page[keyOf(one)]) result.arrived += 1; });
      placed(made, ctx);
      last = made;
    });
    Object.keys(mine).forEach(function (id) {
      if (exists[id]) return;
      if (drawPanel(mine[id], null, doc, ctx, result, everywhere)) { keep[id] = true; mine[id].removeAttribute("id"); } else mine[id].remove();
    });
    drawTabs(doc, fragment, keep);
    if (exists[current] || keep[current]) {
      showTab(doc, current);
    } else {
      var landing = list(fragment.querySelectorAll("a[data-qa-tab]")).filter(function (one) { return one.getAttribute("aria-current") === "page"; })[0];
      if (landing && showTab(doc, landing.getAttribute("data-qa-tab"))) {
        if (win.history && win.history.replaceState) win.history.replaceState(null, "", landing.getAttribute("href"));
        result.landed = wasNamed + " has no ticket waiting now, so this is " + tabLabel(doc, landing.getAttribute("data-qa-tab")) + ".";
      }
    }
    var anchored = anchor && (doc.contains(anchor.el) ? anchor.el : ctx.moved && ctx.moved.from === anchor.el ? ctx.moved.to : null);
    ctx.moved = null;
    if (anchored && win.scrollBy) {
      var moved = anchored.getBoundingClientRect().top - anchor.top;
      if (moved) win.scrollBy(0, moved);
    }
    return result;
  }

  // A unit he has left is drawn now from the newer copy kept for it; a ticket that had left, and that he has left, goes. A tab kept only
  // for him goes when its last unit has (and the page shows the tab the service would open, if that one was on view).
  function release(doc, ctx, win) {
    var anchor = anchorOf(doc);
    ctx.moved = null;
    list(doc.querySelectorAll("[data-qa-unit]")).forEach(function (one) {
      var key = keyOf(one);
      if (holdsHim(one, doc, one.hasAttribute("data-qa-gone"))) return;     // a unit that goes is not drawn again: any focus in it holds it
      if (one.hasAttribute("data-qa-gone")) {
        if (one.hasAttribute("data-qa-saved") && ctx.lines) ctx.lines.say(NOTE_IS_KEPT.replace("%s", tabLabel(doc, "planning") || "Planning"));
        one.remove();
        delete ctx.newer[key];
        return;
      }
      if (!ctx.newer[key]) return;
      var fresh = ctx.newer[key];
      var acts = actsOf(one);
      var keepBlock = key in ctx.markedActs && Boolean(acts) && printOf(acts).whole !== ctx.markedActs[key];
      delete ctx.newer[key];
      delete ctx.markedActs[key];
      removeMark(one);
      drawUnit(one, fresh, doc, ctx, keepBlock);
      if (keepBlock) ctx.stale = true;            // the newer copy is older than that block: the next ask draws afresh
    });
    // The page does not jump when a unit is drawn here (W-H7 fix 4): what had the focus, or the summary that has it again, stays put.
    var anchored = anchor && (doc.contains(anchor.el) ? anchor.el : ctx.moved && ctx.moved.from === anchor.el ? ctx.moved.to : null);
    ctx.moved = null;
    if (anchored && win.scrollBy) {
      var shift = anchored.getBoundingClientRect().top - anchor.top;
      if (shift) win.scrollBy(0, shift);
    }
    panelsOf(doc).forEach(function (panel) {
      if (panel.hasAttribute("id") || unitsIn(panel).length) return;     // a kept panel has lost its id: it is one of these
      var id = panel.getAttribute("data-qa-panel");
      var was = currentTab(doc) === id;
      linksOf(doc).forEach(function (link) { if (link.getAttribute("data-qa-tab") === id && link.closest("li")) link.closest("li").remove(); });
      panel.remove();
      var first = linksOf(doc)[0];
      if (was && first && showTab(doc, first.getAttribute("data-qa-tab")) && win.history && win.history.replaceState) {
        win.history.replaceState(null, "", first.getAttribute("href"));
      }
    });
    if (ctx.lines) ctx.lines.count();
    if (ctx.pending && ctx.watch) { ctx.pending = false; ctx.watch(); }
  }

  // He asked for the newer state of a unit he is in: drawn at once. What he typed goes back in the box of the same name, with the focus;
  // with no such box it is shown, to copy.
  function showNewer(doc, ctx, key) {
    var unit = list(doc.querySelectorAll("[data-qa-unit]")).filter(function (one) { return keyOf(one) === key; })[0];
    var fresh = ctx.newer[key];
    if (!unit || !fresh) return;
    var typed = list(unit.querySelectorAll("textarea")).filter(function (one) { return one.value !== one.defaultValue; })
      .map(function (one) { return { el: one, id: one.getAttribute("id"), value: one.value }; });
    delete ctx.newer[key];
    delete ctx.markedActs[key];
    removeMark(unit);
    var now = drawUnit(unit, fresh, doc, ctx);
    var lost = [], focus = null;
    typed.forEach(function (one) {
      var box = one.id ? doc.getElementById(one.id) : null;
      if (box && now.contains(box)) {
        if (box !== one.el) box.value = one.value;
        focus = focus || box;
      } else {
        lost.push(one.value);
      }
    });
    if (lost.length) {
      var kept = doc.createElement("div");
      kept.className = "qa-kept qa-problem";
      kept.setAttribute("tabindex", "-1");
      var words = doc.createElement("p");
      words.textContent = KEPT;
      var text = doc.createElement("pre");
      text.className = "qa-plain";
      text.textContent = lost.join("\n\n");
      kept.appendChild(words);
      kept.appendChild(text);
      now.insertBefore(kept, now.firstChild);
      focus = focus || kept;
    }
    var target = focus || actsOf(now);
    if (target && target.focus) target.focus({ preventScroll: true });
    if (ctx.lines) ctx.lines.count();
    if (ctx.pending && ctx.watch) { ctx.pending = false; ctx.watch(); }
  }

  // The section of a ticket that left, after its note was kept as a draft (the service's answer marks the sentence
  // data-qa-draft-saved): the sentence is put in that section, where he was, with the focus; its box goes (its text is the draft now);
  // a button shows the tab that holds the draft. False, and nothing done, for anything else (a refusal keeps the box and the text).
  function savedElsewhere(doc, ctx, form, fresh) {
    var said = fresh.querySelector ? fresh.querySelector("[data-qa-draft-saved]") : null;
    var unit = form.closest ? form.closest("[data-qa-unit]") : null;
    if (!said || !unit || !unit.hasAttribute("data-qa-gone")) return false;
    var acts = actsOf(unit);
    var block = doc.createElement("div");
    block.className = "qa-acts";
    if (acts && acts.getAttribute("id")) block.setAttribute("id", acts.getAttribute("id"));
    var sentence = doc.importNode(said, true);
    sentence.removeAttribute("data-qa-draft-saved");
    var show = doc.createElement("button");
    show.setAttribute("type", "button");
    show.className = "qa-btn";
    show.setAttribute("data-qa-show-orphans", "");
    show.textContent = SHOW_ORPHANS;
    block.appendChild(sentence);
    block.appendChild(show);
    removeMark(unit);
    delete ctx.newer[keyOf(unit)];
    unit.setAttribute("data-qa-saved", "");
    if (acts) acts.replaceWith(block); else unit.appendChild(block);
    sentence.setAttribute("tabindex", "-1");
    sentence.focus({ preventScroll: true });
    ctx.stale = true;              // the notes block on the other tab is drawn again at the next ask, with the draft in it
    if (ctx.lines) ctx.lines.count();
    return true;
  }

  // The page's two status lines (W-H7 fix 1). Each is true at every moment it is shown.
  // - The live line ([data-qa-said], polite) says an event once: what a draw changed, and a state beginning or ending (the board or this
  //   service not answering, and answering again; signed out; the switch turned off). It is cleared, silently, config.said_ms after it
  //   was said, and at once when a section it says is held back is released. Signed out and switched off stay: they stay true.
  // - The held line ([data-qa-held], not live) says what is held back now, counted from the page each time a unit is drawn, marked or
  //   released, and is empty when nothing is. Correcting it is never announced.
  function makeLines(win, doc, config) {
    var region = doc.querySelector("[data-qa-said]");
    var heldEl = doc.querySelector("[data-qa-held]");
    var lines = { timer: null, heldAt: 0 };
    lines.clear = function () {
      if (lines.timer) win.clearTimeout(lines.timer);
      lines.timer = null;
      lines.heldAt = 0;
      if (region && region.textContent !== "") region.textContent = "";
    };
    // `options.held`: the words say a section is held back; `options.keep`: they stay; `options.signIn`: a sign-in link follows.
    lines.say = function (words, options) {
      if (!region || !words) return;
      options = options || {};
      if (lines.timer) win.clearTimeout(lines.timer);
      lines.timer = null;
      region.textContent = words;
      if (options.signIn) {
        var link = doc.createElement("a");
        link.setAttribute("href", "/signin");
        link.setAttribute("target", "_blank");
        link.setAttribute("rel", "noopener");
        link.textContent = " Sign in again (opens in a new tab).";
        region.appendChild(link);
      }
      lines.heldAt = options.held ? heldCount(doc) : 0;
      if (!options.keep) lines.timer = win.setTimeout(lines.clear, config.said_ms);
    };
    lines.count = function () {
      var n = heldCount(doc);
      var words = n === 0 ? "" : n === 1 ? HELD_ONE : HELD_MANY.replace("%s", String(n));
      if (heldEl && heldEl.textContent !== words) heldEl.textContent = words;
      if (lines.heldAt && n < lines.heldAt) lines.clear();     // a section it said was held back is not any more
    };
    return lines;
  }

  // One sentence for a screen reader, said once for a draw: "2 tickets arrived, 1 left and 1 changed."; "" when nothing it would say
  // changed (an age, the head's own words).
  function announcement(result) {
    var parts = [];
    var noun = function (n) { return n === 1 ? " ticket " : " tickets "; };
    [["arrived", "arrived"], ["left", "left"], ["changed", "changed"]].forEach(function (pair) {
      var n = result[pair[0]];
      if (n) parts.push(n + (parts.length ? " " : noun(n)) + pair[1]);
    });
    if (result.held) parts.push(result.held + (parts.length ? " " : noun(result.held)) + (result.held === 1 ? "is held back while you are in it" : "are held back while you are in them"));
    var words = parts.length > 1 ? parts.slice(0, -1).join(", ") + " and " + parts[parts.length - 1] + "." : parts.length ? parts[0] + "." : "";
    return result.landed ? (words ? words + " " : "") + result.landed : words;
  }

  // Starts the asking, when the page carries #qa-refresh (the switch is on). `watch` starts the held and pending watch again, for a
  // block drawn with data-qa-pending. Returns { stop, release }, or null with the switch off.
  function startRefresh(win, doc, watch, archive, held) {
    var el = doc.querySelectorAll("#qa-refresh")[0];
    if (!el) return null;
    var config = JSON.parse(el.getAttribute("data-qa-refresh"));
    var frame = /(^|[?&])frame=1(&|$)/.test(win.location.search);
    var lines = makeLines(win, doc, config);
    var ctx = { newer: {}, markedActs: {}, page: {}, watch: watch, pending: false, stale: false, lines: lines, held: held || null, settling: {}, moved: null };
    var state = { version: el.getAttribute("data-qa-version"), ages: el.getAttribute("data-qa-ages"), delay: config.poll_ms, timer: null,
                  stopped: false, asking: false, serviceOk: true, boardOk: true, notes: [], notesHeld: false };
    var heard = function (text) { var line = doc.querySelector("[data-qa-heard]"); if (line) line.textContent = text; };
    // The lines that say an age (the head's "Read N ago", a pull request list's, a place's "as of N ago"): covered while the page does not
    // ask, each kept to be put back when an answer comes (a draw then gives the fresh ones).
    var covered = [];
    var cover = function (words) {
      heard(words);
      if (covered.length) return;
      list(doc.querySelectorAll("[data-qa-read], .qa-age")).forEach(function (one) { covered.push([one, one.textContent]); one.textContent = READ_STOPPED; });
      list(doc.querySelectorAll(".qa-place")).forEach(function (one) {
        list(one.childNodes).forEach(function (text) {
          if (text.nodeType !== 3 || !/, as of .* ago\./.test(text.textContent)) return;
          covered.push([text, text.textContent]);
          text.textContent = text.textContent.replace(/, as of .* ago\./, AS_OF_STOPPED);
        });
      });
      ctx.stale = true;
    };
    var uncover = function (found) {
      covered.forEach(function (pair) { if (doc.contains(pair[0])) pair[0].textContent = pair[1]; });
      covered = [];
      var read = doc.querySelector("[data-qa-read]");
      if (read && found.read) read.textContent = String(found.read);
    };
    var cancel = function () { if (state.timer) win.clearTimeout(state.timer); state.timer = null; };
    var schedule = function () { cancel(); if (!state.stopped && doc.visibilityState !== "hidden") state.timer = win.setTimeout(ask, state.delay); };
    var stop = function () {
      state.stopped = true;
      cancel();
      // It no longer looks for changes, so a held press is no longer drawn by it: W-H4's sentences are true again.
      if (held && held.stopped) held.stopped();
      else list(doc.querySelectorAll(".qa-watch")).forEach(function (one) { if (one.textContent === HELD_POLLED) one.textContent = STOPPED; });
    };
    var failed = function () {
      state.delay = nextDelay(state.delay, config, false);
      cover(NO_SERVICE.replace("%s", String(Math.round(state.delay / 1000))));
      if (state.serviceOk) { state.serviceOk = false; state.notes.push(SERVICE_LOST); }
    };
    var refused = function (response) {
      if (response.status === 401) { stop(); cover(STOPPED_SIGNED_OUT); lines.say(SIGNED_OUT, { keep: true, signIn: true }); return true; }
      if (response.status === 404) { stop(); cover(SWITCHED_OFF); lines.say(SWITCHED_OFF, { keep: true }); return true; }
      if (!response.ok) { failed(); return true; }
      return false;
    };
    var get = function (url) { return win.fetch(url, { method: "GET", credentials: "same-origin" }); };
    var draw = function () {
      var tab = currentTab(doc);
      var sub = archive && archive.open() ? "&sub=archive" : "";            // W-H11: the tab row's links keep the Archive
      return get("/view/board?tab=" + encodeURIComponent(tab) + sub + (frame ? "&frame=1" : "")).then(function (response) {
        if (refused(response)) return undefined;
        return response.text().then(function (html) {
          var fragment = new win.DOMParser().parseFromString(html, "text/html").body.querySelector("[data-qa-fragment]");
          if (!fragment) return failed();
          var result = drawBoard(doc, fragment, ctx, win);
          ctx.stale = false;
          state.version = fragment.getAttribute("data-qa-version");
          state.ages = fragment.getAttribute("data-qa-ages");
          el.setAttribute("data-qa-version", state.version);
          el.setAttribute("data-qa-ages", state.ages);
          lines.count();
          var words = announcement(result);
          if (words) { state.notes.push(words); state.notesHeld = result.held > 0; }
          if (ctx.pending && watch) { ctx.pending = false; watch(); }
          return undefined;
        });
      });
    };
    var ask = function () {
      state.timer = null;
      if (state.stopped || state.asking) return;
      state.asking = true;
      var extra = archive ? archive.pollQuery() : "";                        // W-H11: an open Archive is named, so its first ten are watched
      get("/view/version" + (frame ? "?frame=1" : "") + (extra ? (frame ? "&" : "?") + extra : "")).then(function (response) {
        if (refused(response)) return undefined;
        return response.json().then(function (found) {
          uncover(found);
          heard(String(found.heard || ""));
          state.delay = nextDelay(state.delay, config, true);       // the service answered; a board that did not is the service's to back off
          if (!state.serviceOk) { state.serviceOk = true; state.notes.push(SERVICE_BACK); }
          if (archive && found.archive) archive.answered(String(found.archive));
          var boardOk = Boolean(found.board_ok);
          if (boardOk !== state.boardOk) { state.boardOk = boardOk; state.notes.push(boardOk ? BOARD_BACK : BOARD_LOST); }
          if (!ctx.stale && String(found.version) === state.version && String(found.ages) === state.ages) return release(doc, ctx, win);
          return draw();
        });
      }).catch(failed).then(function () {
        state.asking = false;
        if (state.notes.length && !state.stopped) lines.say(state.notes.join(" "), { held: state.notesHeld });
        state.notes = [];
        state.notesHeld = false;
        schedule();
      });
    };
    var later = function () { win.setTimeout(function () { release(doc, ctx, win); }, 0); };
    doc.addEventListener("focusout", later);
    doc.addEventListener("toggle", later, true);          // an opener closing; toggle does not bubble, so it is heard on the way down
    doc.addEventListener("click", function (event) {
      var orphans = event.target && event.target.closest ? event.target.closest("button[data-qa-show-orphans]") : null;
      if (orphans) {
        event.preventDefault();
        var link = linksOf(doc).filter(function (one) { return one.getAttribute("data-qa-tab") === "planning"; })[0];
        if (showTab(doc, "planning") && link && win.history && win.history.replaceState) win.history.replaceState(null, "", link.getAttribute("href"));
        var block = doc.getElementById("acts-orphans");
        if (block) block.focus({ preventScroll: false });
        return;
      }
      var button = event.target && event.target.closest ? event.target.closest("button[data-qa-show-newer]") : null;
      if (!button) return;
      event.preventDefault();
      showNewer(doc, ctx, button.getAttribute("data-qa-show-newer"));
    });
    doc.addEventListener("visibilitychange", function () {
      if (state.stopped) return;
      cancel();
      if (doc.visibilityState === "hidden") { cover(STOPPED_HIDDEN); return; }
      heard(ASKING_AGAIN);
      ask();                                                 // back in front: ask at once
    });
    schedule();
    return { stop: stop, release: function () { release(doc, ctx, win); }, asking: function () { return !state.stopped; },
             heldOver: function () { ctx.stale = true; },       // the held watch ran out: the next ask draws afresh, so a settle it missed is seen
             elsewhere: function (form, fresh) { return savedElsewhere(doc, ctx, form, fresh); } };
  }

  // --- W-H11: the Archive (the `archive` switch; with it off the page has no [data-qa-archives] and none of this runs) ---
  // Each tab has two sub-tabs, its waiting tickets and its Archive, in the address (`sub=archive`). They are plain links; with script a
  // click shows the other one in place (the waiting tickets stay in the page, hidden, with anything typed in them), and a tab's Archive is
  // fetched the first time it is shown. An open Archive shows ten closed tickets; reaching its end (the "Show 10 more" link at its foot
  // coming into view, or pressed) fetches the next ten once, which are added after the last: nothing above them is drawn again, and the
  // focus stays where it was. A ticket's rundown is fetched when its opener is opened. Everything inserted is the service's own HTML.
  var MORE_FAILED = "The next ones could not be loaded just now. The link here tries again.";
  var MORE_SIGNED_OUT = "You have been signed out, so no more can be loaded here. Copy anything you typed, then sign in again.";
  var ARCHIVE_LOADING = "The Archive is being loaded.";
  var LEFT_ARCHIVE = " has left the Archive: it was reopened. What you typed is still in the box: Save note keeps it as a draft.";

  // A tab link's address with the Archive in it, or without. The service writes `sub` last, after the tab.
  function withSub(href, on) {
    var bare = String(href || "").replace("&sub=archive", "");
    return on ? bare + "&sub=archive" : bare;
  }

  function startArchive(win, doc, deps) {
    var holder = doc.querySelectorAll("[data-qa-archives]")[0];          // (querySelectorAll: the smallest stand-ins of the tests have only that)
    var waiting = doc.querySelectorAll("[data-qa-waiting]")[0];
    if (!holder || !waiting) return null;
    // The page size and the waits are the service's (archive.config), read from the page so the two cannot drift.
    var config = JSON.parse(holder.getAttribute("data-qa-archive-config"));
    var ARCHIVE_RETRY_MS = config.retry_ms;
    var frame = /(^|[?&])frame=1(&|$)/.test(win.location.search) ? "&frame=1" : "";
    var later = deps.later || function (fn, ms) { return win.setTimeout(fn, ms); };
    var Observer = deps.IntersectionObserver || win.IntersectionObserver;
    var loading = new WeakSet(), asking = new WeakSet();
    var fetchPage = function (url) { return win.fetch(url, { method: "GET", credentials: "same-origin" }); };
    var parsed = function (html) { return new win.DOMParser().parseFromString(html, "text/html").body; };
    var open = function () { return waiting.hasAttribute("hidden"); };
    var sections = function () { return list(holder.querySelectorAll("[data-qa-archive]")); };
    var sectionOf = function (tab) { return sections().filter(function (one) { return one.getAttribute("data-qa-archive") === tab; })[0] || null; };
    var itemsUrl = function (tab) { return "/archive/items?tab=" + encodeURIComponent(tab) + frame; };
    var observer = Observer ? new Observer(function (entries) {
      entries.forEach(function (one) { if (one.isIntersecting) more(one.target); });
    }) : null;

    function watchFoot(section) {
      var foot = section.querySelector("[data-qa-archive-foot]");
      if (observer && foot && foot.querySelector("a[data-qa-archive-more]")) observer.observe(foot);
    }

    // After the new ten are in and the page has laid them out: watched afresh, so a foot still in view loads once more, and one pushed
    // out of view waits until it is reached again.
    function afterLayout(fn) {
      if (win.requestAnimationFrame) win.requestAnimationFrame(function () { later(fn, 0); }); else later(fn, 0);
    }

    function footSays(foot, words) {
      var old = foot.querySelector("[data-qa-archive-said]");
      if (old) old.remove();
      var note = doc.createElement("span");
      note.className = "qa-problem";
      note.setAttribute("data-qa-archive-said", "");
      note.setAttribute("role", "status");
      note.textContent = " " + words;
      foot.appendChild(note);
    }

    // The next ten after the last the list holds, once: a load in flight for this list ignores every other reach of its end.
    function more(foot) {
      var section = foot.closest ? foot.closest("[data-qa-archive]") : null;
      var link = foot.querySelector("a[data-qa-archive-more]");
      var listed = section ? section.querySelector("[data-qa-archive-list]") : null;
      if (!section || !link || !listed || section.hasAttribute("hidden") || !open() || loading.has(section)) return undefined;
      loading.add(section);
      var count = listed.querySelectorAll("[data-qa-archived]").length;
      var url = "/archive/items?tab=" + encodeURIComponent(section.getAttribute("data-qa-archive")) + "&after="
        + encodeURIComponent(foot.getAttribute("data-qa-archive-after") || "") + "&count=" + count + frame;
      var ok = false;
      return fetchPage(url).then(function (response) {
        if (response.status === 401) { footSays(foot, MORE_SIGNED_OUT); return undefined; }
        if (!response.ok) throw new Error("not answered");
        return response.text().then(function (html) {
          var part = parsed(html).querySelector("[data-qa-archive-part]");
          var fresh = part ? part.querySelector("[data-qa-archive-foot]") : null;
          if (!fresh) throw new Error("not a part");
          var have = {};
          list(listed.querySelectorAll("[data-qa-archived]")).forEach(function (one) { have[one.getAttribute("data-qa-archived")] = true; });
          list(part.querySelectorAll("[data-qa-archived]")).forEach(function (one) {
            if (!have[one.getAttribute("data-qa-archived")]) listed.appendChild(doc.importNode(one, true));
          });
          if (observer) observer.unobserve(foot);
          foot.setAttribute("data-qa-archive-after", fresh.getAttribute("data-qa-archive-after") || "");
          var said = foot.querySelector("[data-qa-archive-said]");
          if (said) said.remove();
          var freshLink = fresh.querySelector("a[data-qa-archive-more]");
          if (freshLink) {
            link.setAttribute("href", freshLink.getAttribute("href"));        // the same link: the focus, if it is there, stays on it
          } else {
            var had = doc.activeElement === link;
            list(foot.childNodes).forEach(function (child) { foot.removeChild(child); });
            list(fresh.childNodes).forEach(function (child) { foot.appendChild(doc.importNode(child, true)); });
            if (had) { foot.setAttribute("tabindex", "-1"); foot.focus({ preventScroll: true }); }
          }
          ok = true;
          return undefined;
        });
      }).catch(function () { footSays(foot, MORE_FAILED); }).then(function () {
        loading.delete(section);
        if (ok) afterLayout(function () { watchFoot(section); });
      });
    }

    // A section the service is still reading: asked for again after each delay until it is a list (nothing in it can hold text).
    function fill(section, attempt) {
      if (attempt >= ARCHIVE_RETRY_MS.length) return;
      later(function () {
        if (!section.isConnected) return;
        fetchPage(itemsUrl(section.getAttribute("data-qa-archive"))).then(function (response) {
          return response.ok ? response.text() : "";
        }).then(function (html) {
          var fresh = html ? parsed(html).querySelector("[data-qa-archive]") : null;
          if (!fresh || fresh.getAttribute("data-qa-archive-state") === "reading" || !section.isConnected) return fill(section, attempt + 1);
          return place(section, fresh);
        }).catch(function () { fill(section, attempt + 1); });
      }, ARCHIVE_RETRY_MS[attempt]);
    }

    // A fetched section takes the place of `old`, shown or hidden as `old` was, and starts its own watching.
    function place(old, fresh) {
      var made = doc.importNode(fresh, true);
      if (old.hasAttribute("hidden")) made.setAttribute("hidden", ""); else made.removeAttribute("hidden");
      old.replaceWith(made);
      begin(made);
      return made;
    }

    function begin(section) {
      watchFoot(section);
      if (section.getAttribute("data-qa-archive-state") === "reading") fill(section, 0);
      list(section.querySelectorAll("details[data-qa-rundown]")).forEach(function (one) { if (one.open) rundown(one, 0); });
    }

    // The Archive of a tab, fetched the first time it is shown.
    function load(tab) {
      var made = doc.createElement("section");
      made.className = "qa-archive";
      made.setAttribute("data-qa-archive", tab);
      made.setAttribute("data-qa-archive-state", "loading");
      var words = doc.createElement("p");
      words.className = "qa-empty";
      words.setAttribute("role", "status");
      words.textContent = ARCHIVE_LOADING;
      made.appendChild(words);
      holder.appendChild(made);
      fetchPage(itemsUrl(tab)).then(function (response) { return response.ok ? response.text() : ""; }).then(function (html) {
        var fresh = html ? parsed(html).querySelector("[data-qa-archive]") : null;
        if (fresh && made.isConnected) place(made, fresh); else if (made.isConnected) fill(made, 0);
      }).catch(function () { if (made.isConnected) fill(made, 0); });
    }

    // Shows the waiting tickets or the Archive of the tab on view, and keeps every link and field that carries the tab saying which.
    function show(sub, tab) {
      var on = sub === "archive";
      if (on) waiting.setAttribute("hidden", ""); else waiting.removeAttribute("hidden");
      sections().forEach(function (one) {
        if (on && one.getAttribute("data-qa-archive") === tab) one.removeAttribute("hidden"); else one.setAttribute("hidden", "");
      });
      var base = linksOf(doc).filter(function (one) { return one.getAttribute("data-qa-tab") === tab; })[0];
      linksOf(doc).forEach(function (one) { one.setAttribute("href", withSub(one.getAttribute("href"), on)); });
      list(doc.querySelectorAll("a[data-qa-sub]")).forEach(function (one) {
        var mine = one.getAttribute("data-qa-sub");
        if (mine === sub) one.setAttribute("aria-current", "page"); else one.removeAttribute("aria-current");
        if (base) one.setAttribute("href", withSub(base.getAttribute("href"), mine === "archive"));
      });
      list(doc.querySelectorAll("input[data-qa-sub-field]")).forEach(function (one) {
        if (!one.closest("[data-qa-archive]")) one.value = on ? "archive" : "";
      });
      if (on && !sectionOf(tab)) load(tab);
    }

    // A rundown, fetched when its opener is opened; asked again while the service is reading it.
    function rundown(details, attempt) {
      var body = details.querySelector("[data-qa-rundown-body]");
      if (!body || body.getAttribute("data-qa-rundown-state") === "read" || asking.has(details)) return;
      asking.add(details);
      fetchPage("/archive/rundown?ticket=" + encodeURIComponent(details.getAttribute("data-qa-rundown")) + frame).then(function (response) {
        return response.ok ? response.text() : "";
      }).then(function (html) {
        asking.delete(details);
        var fresh = html ? parsed(html).querySelector("[data-qa-rundown-body]") : null;
        var now = details.querySelector("[data-qa-rundown-body]");
        if (!fresh || !now) return;
        now.replaceWith(doc.importNode(fresh, true));
        if (fresh.getAttribute("data-qa-rundown-state") === "reading" && attempt < ARCHIVE_RETRY_MS.length) {
          later(function () { if (details.open && details.isConnected) rundown(details, attempt + 1); }, ARCHIVE_RETRY_MS[attempt]);
        }
      }).catch(function () { asking.delete(details); });
    }

    // The open view's poll said the first ten of the open Archive moved: they are drawn again, each one he is not in; one that left the
    // Archive goes (or, while he is in it, says so and stays); a new one is put where the service has it. Below the first ten nothing is
    // touched. One he is in keeps the old version on the section, so the next answer tries again.
    function answered(version) {
      var section = open() ? sectionOf(currentTab(doc)) : null;
      if (!section || section.getAttribute("data-qa-archive-version") === version || loading.has(section)) return;
      fetchPage(itemsUrl(section.getAttribute("data-qa-archive"))).then(function (response) {
        return response.ok ? response.text() : "";
      }).then(function (html) {
        var fresh = html ? parsed(html).querySelector("[data-qa-archive]") : null;
        if (fresh && section.isConnected && !loading.has(section)) merge(section, fresh);
      }).catch(function () { return undefined; });
    }

    function merge(section, fresh) {
      var listed = section.querySelector("[data-qa-archive-list]");
      if (!listed || fresh.getAttribute("data-qa-archive-state") !== "list") {
        if (!listed) place(section, fresh);
        return;
      }
      var keys = {};
      String(fresh.getAttribute("data-qa-archive-keys") || "").split(" ").forEach(function (one) { if (one) keys[one] = true; });
      var kept = false;
      list(listed.children).forEach(function (one) {
        var key = one.getAttribute("data-qa-archived");
        if (keys[key]) return;
        if (!holdsHim(one, doc, true)) { one.remove(); return; }
        kept = true;
        if (!one.hasAttribute("data-qa-archive-gone")) {
          one.setAttribute("data-qa-archive-gone", "");
          var named = one.querySelector("h3 a");
          var note = doc.createElement("p");
          note.className = "qa-problem";
          note.textContent = (named ? named.textContent : "This ticket") + LEFT_ARCHIVE;
          one.insertBefore(note, one.firstChild);
        }
      });
      var mine = {};
      list(listed.children).forEach(function (one) { mine[one.getAttribute("data-qa-archived")] = one; });
      var cursor = null;
      list(fresh.querySelectorAll("[data-qa-archived]")).forEach(function (one) {
        var key = one.getAttribute("data-qa-archived");
        var old = mine[key];
        if (!old) {
          var made = doc.importNode(one, true);
          insertAfter(listed, made, cursor);
          cursor = made;
          return;
        }
        var oldActs = actsOf(old), freshActs = actsOf(one);
        var changed = printOf(old).stable !== printOf(one).stable || (oldActs && freshActs && printOf(oldActs).stable !== printOf(freshActs).stable);
        if (changed && holdsHim(old, doc, true)) kept = true;
        else if (changed) { var drawn = doc.importNode(one, true); old.replaceWith(drawn); old = drawn; }
        cursor = old;
      });
      section.setAttribute("data-qa-archive-keys", fresh.getAttribute("data-qa-archive-keys") || "");
      if (!kept) section.setAttribute("data-qa-archive-version", fresh.getAttribute("data-qa-archive-version") || "");
    }

    doc.addEventListener("click", function (event) {
      if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      var target = event.target && event.target.closest ? event.target : null;
      if (!target) return;
      var sub = target.closest("a[data-qa-sub]");
      if (sub && !event.defaultPrevented && win.history && win.history.replaceState) {
        event.preventDefault();
        show(sub.getAttribute("data-qa-sub"), currentTab(doc));
        win.history.replaceState(null, "", sub.getAttribute("href"));
        return;
      }
      var tab = target.closest("a[data-qa-tab]");
      if (tab && event.defaultPrevented && open()) { show("archive", tab.getAttribute("data-qa-tab")); return; }     // tabClick showed it
      var link = target.closest("a[data-qa-archive-more]");
      if (link && !event.defaultPrevented) { event.preventDefault(); more(link.closest("[data-qa-archive-foot]")); }
    });
    // An opener opened: its rundown is fetched. `toggle` does not bubble, so it is heard on the way down.
    doc.addEventListener("toggle", function (event) {
      var details = event.target && event.target.closest ? event.target.closest("details[data-qa-rundown]") : null;
      if (details && details === event.target && details.open) rundown(details, 0);
    }, true);
    sections().forEach(begin);
    return {
      open: open, answered: answered, more: more, show: show,
      pollQuery: function () { return open() ? "tab=" + encodeURIComponent(currentTab(doc)) + "&sub=archive" : ""; }
    };
  }

  function inPlace(win, doc) {
    doc.addEventListener("click", function (event) { tabClick(event, doc, win.history); });
    var latest = 0;
    var delays = watchDelays(doc.body);
    var refresher = null;
    var over = false;                 // the latest held watch has run its course (W-H7 fix 4)
    // Whether the page asks by itself (the self-refresh switch on, and not stopped). The load's watch starts before the refresh does:
    // until then, the switch's element says it.
    var polling = function () { return refresher ? refresher.asking() : Boolean(doc.querySelectorAll("#qa-refresh")[0]); };
    // While the page asks by itself and is not in front, the watches ask nothing either (W-H7 fix 5); with the switch off, as before.
    var paused = function () { return polling() && doc.visibilityState === "hidden"; };
    // The held line: `running`, the held watch still asks; else it has run out (and the poll, if the page asks, draws how it ended).
    var words = function (running) {
      if (!polling()) return running ? WATCHING : STOPPED;
      if (doc.visibilityState === "hidden") return running ? HELD_HIDDEN : HELD_POLLED_HIDDEN;
      return running ? WATCHING : HELD_POLLED;
    };
    var retell = function () {
      list(doc.querySelectorAll(".qa-watch")).forEach(function (one) {
        var text = one.textContent;
        var running = text === WATCHING || text === HELD_HIDDEN;
        if (running || text === HELD_POLLED || text === HELD_POLLED_HIDDEN || text === STOPPED) {
          var now = words(running);
          if (now !== text) one.textContent = now;
        }
      });
    };
    var hush = function () { quietReload(doc, polling()); };
    var sectionDeps = function () {
      var frame = /(^|[?&])frame=1(&|$)/.test(win.location.search) ? "&frame=1" : "";
      return { doc: doc, sectionUrl: function (key, held) { return "/section?key=" + encodeURIComponent(key) + (held ? "&held=1" : "") + frame; },
               DOMParser: win.DOMParser, fetch: win.fetch.bind(win), words: words };
    };
    // The watch's next ask. Not in front (while the page asks by itself), it is kept, not made, and made at once when the page is in
    // front again: time hidden uses up none of the watch's asks.
    var waits = { timer: null, task: null };
    var later = function (task, ms) {
      hush();
      waits.task = task;
      waits.timer = null;
      if (paused()) return;
      var timer = win.setTimeout(function () {
        if (waits.task !== task) { task(); return; }        // an earlier watch's: it sees it is not the latest and ends
        waits.timer = null;
        if (paused()) return;
        waits.task = null;
        task();
      }, ms);
      waits.timer = timer;
    };
    doc.addEventListener("visibilitychange", function () {
      if (!polling()) return;
      if (doc.visibilityState === "hidden") {
        if (waits.timer) win.clearTimeout(waits.timer);
        waits.timer = null;
        retell();
        return;
      }
      retell();
      var task = waits.timer ? null : waits.task;
      if (task) { waits.task = null; task(); }               // back in front: the ask that was due is made at once
    });
    // A press, or the load, starts a watch from the first delay; one begun earlier stops.
    var watch = function () {
      if (!win.fetch) return;
      latest += 1;
      var mine = latest;
      over = false;
      var ended = function () { hush(); if (mine !== latest) return; over = true; if (refresher) refresher.heldOver(); };
      watchPressed(sectionDeps(), delays.pending, later, ended, function () { return mine === latest; }, delays.held);
    };
    // The one held section of this id, asked for as the held watch asks; how many sections are still pending after it.
    var settleHeld = function (id) {
      var deps = sectionDeps();
      deps.only = function (one) { return one.id === id; };
      return refreshPressed(deps).then(function (left) { hush(); return left; });
    };
    watch();
    var archive = win.fetch ? startArchive(win, doc, {}) : null;
    refresher = win.fetch ? startRefresh(win, doc, watch, archive, { over: function () { return over; }, settle: settleHeld,
                                                                     stopped: function () { retell(); hush(); } }) : null;
    // The bubble's overlay closing: the page stops asking, the held watch included (the frame is removed a moment later).
    if (refresher) refresher.close = function () {
      latest += 1;
      if (waits.timer) win.clearTimeout(waits.timer);
      waits.timer = null;
      waits.task = null;
      refresher.stop();
    };
    doc.addEventListener("submit", function (event) {
      var form = event.target;
      if (!form.matches || !form.matches("form[data-qa-inplace]") || !win.fetch) return;
      event.preventDefault();
      submitInPlace(form, event.submitter || null, {
        FormData: win.FormData, URLSearchParams: win.URLSearchParams, DOMParser: win.DOMParser, doc: doc,
        fetch: win.fetch.bind(win), watch: watch, after: refresher ? refresher.release : null,
        elsewhere: refresher ? refresher.elsewhere : null
      });
    });
    return refresher;
  }

  function start(win, doc) {
    var refresher = inPlace(win, doc);
    var body = doc.body;
    if (body.getAttribute("data-qa-framed") !== "1" || win.parent === win) return;
    var origins = parseOrigins(body.getAttribute("data-qa-origins"));
    var ancestors = win.location.ancestorOrigins;
    var targets = targetOrigins(ancestors && ancestors.length ? ancestors[0] : null, doc.referrer, origins);
    doc.addEventListener("keydown", function (event) {
      if (event.key === "Escape") post(win.parent, CLOSE, targets);
    });
    win.addEventListener("message", function (event) {
      // The page is closing the panel: no field keeps focus in a frame that is going away, and the page stops asking for changes (the
      // frame is removed a moment later; opening the panel again loads the view afresh, which asks at once).
      if (!isClose(event, origins, win.parent)) return;
      if (refresher) refresher.close();
      if (doc.activeElement) doc.activeElement.blur();
    });
    post(win.parent, READY, targets);
    // The sign-in's first field, and nothing else: a note box must not take focus when the view opens.
    var field = doc.querySelector("form[action^='/signin'] input:not([type=hidden])");      // Chrome ignores autofocus in a frame
    if (field) field.focus();
  }

  if (typeof document !== "undefined") {
    if (document.readyState === "complete") start(window, document);
    else window.addEventListener("load", function () { start(window, document); });
  }
  if (typeof module === "object" && module.exports) {
    module.exports = { parseOrigins: parseOrigins, isClose: isClose, post: post, targetOrigins: targetOrigins, sectionId: sectionId, submitInPlace: submitInPlace,
                       refreshPressed: refreshPressed, watchPressed: watchPressed, hasTypedText: hasTypedText, HELD_DELAYS_MS: HELD_DELAYS_MS, watchDelays: watchDelays,
                       busy: busy, markInFlight: markInFlight, watchLine: watchLine, WATCHING: WATCHING, STOPPED: STOPPED, RELOAD: RELOAD,
                       showTab: showTab, tabClick: tabClick, start: start, startRefresh: startRefresh, drawBoard: drawBoard,
                       nextDelay: nextDelay, SHOW_NEWER: SHOW_NEWER, startArchive: startArchive };
  }
})(this);
