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
  // that is to come uses it too. A section skipped because he is busy is tried again at the next ask; nothing he typed is touched.
  function busy(section) {
    var whole = (section.closest && section.closest("article")) || section;
    var flying = Array.prototype.slice.call(section.querySelectorAll("form")).some(function (form) { return inFlight.has(form); });
    return hasTypedText(section) || flying || Array.prototype.slice.call(whole.querySelectorAll("details[open]")).length > 0;
  }

  // A line in a held section that says what the page is doing about it, replacing the one it said before.
  var WATCHING = "This page is asking the board again by itself.";
  var STOPPED = "This page has stopped asking the board; reload it to ask again.";
  function watchLine(section, doc, text) {
    if (!doc.createElement || !section.appendChild) return;
    var old = section.querySelector ? section.querySelector(".qa-watch") : null;
    if (old && old.remove) old.remove();
    var line = doc.createElement("p");
    line.className = "qa-watch";
    line.textContent = text;
    section.appendChild(line);
  }

  // Asks for each pending section and swaps in its new HTML; the number still pending afterwards.
  function refreshPressed(deps) {
    var doc = deps.doc;
    var waiting = pendingSections(doc);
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
        if (held) waiting.filter(isHeld).forEach(function (one) { watchLine(one, deps.doc, STOPPED); });
        if (done) done();
        return;
      }
      if (held) waiting.filter(isHeld).forEach(function (one) { watchLine(one, deps.doc, WATCHING); });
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

  function inPlace(win, doc) {
    doc.addEventListener("click", function (event) { tabClick(event, doc, win.history); });
    var latest = 0;
    // A press, or the load, starts a watch from the first delay; one begun earlier stops.
    var watch = function () {
      if (!win.fetch) return;
      latest += 1;
      var mine = latest;
      var frame = /(^|[?&])frame=1(&|$)/.test(win.location.search) ? "&frame=1" : "";
      var deps = { doc: doc, sectionUrl: function (key, held) { return "/section?key=" + encodeURIComponent(key) + (held ? "&held=1" : "") + frame; },
                   DOMParser: win.DOMParser, fetch: win.fetch.bind(win) };
      watchPressed(deps, PENDING_DELAYS_MS, function (task, ms) { win.setTimeout(task, ms); }, null, function () { return mine === latest; }, HELD_DELAYS_MS);
    };
    watch();
    doc.addEventListener("submit", function (event) {
      var form = event.target;
      if (!form.matches || !form.matches("form[data-qa-inplace]") || !win.fetch) return;
      event.preventDefault();
      submitInPlace(form, event.submitter || null, {
        FormData: win.FormData, URLSearchParams: win.URLSearchParams, DOMParser: win.DOMParser, doc: doc,
        fetch: win.fetch.bind(win), watch: watch
      });
    });
  }

  function start(win, doc) {
    inPlace(win, doc);
    var body = doc.body;
    if (body.getAttribute("data-qa-framed") !== "1" || win.parent === win) return;
    var origins = parseOrigins(body.getAttribute("data-qa-origins"));
    var ancestors = win.location.ancestorOrigins;
    var targets = targetOrigins(ancestors && ancestors.length ? ancestors[0] : null, doc.referrer, origins);
    doc.addEventListener("keydown", function (event) {
      if (event.key === "Escape") post(win.parent, CLOSE, targets);
    });
    win.addEventListener("message", function (event) {
      // The page is closing the panel; no field keeps focus in a frame that is going away.
      if (isClose(event, origins, win.parent) && doc.activeElement) doc.activeElement.blur();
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
                       refreshPressed: refreshPressed, watchPressed: watchPressed, hasTypedText: hasTypedText, HELD_DELAYS_MS: HELD_DELAYS_MS,
                       busy: busy, markInFlight: markInFlight, watchLine: watchLine, WATCHING: WATCHING, STOPPED: STOPPED,
                       showTab: showTab, tabClick: tabClick, start: start };
  }
})(this);
