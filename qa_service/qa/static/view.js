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

  var FAILED = "That did not come back, and the request may have gone through. Nothing on this page was changed. "
    + "What you typed is still in the box; copy it before you reload the page or sign in again, then look at where things stand.";

  // A form with a request in flight: a second submit is ignored, so nothing is sent twice.
  var inFlight = new WeakSet();

  // Posts the form with fetch and puts the one section that comes back in the old one's place. The buttons are off
  // while the request is out. Whatever goes wrong, the form is not posted again (the press may have gone through) and
  // nothing typed is lost: the section says so, and for a refusal by sign-in offers the way back in, in a new tab.
  function submitInPlace(form, submitter, deps) {
    if (inFlight.has(form)) return undefined;
    var doc = deps.doc;
    var seen = 0;
    var failed = function () {
      var section = form.closest(".qa-acts");
      if (!section) return;
      var note = doc.createElement("p");
      note.className = "qa-result";
      note.setAttribute("role", "alert");
      note.textContent = FAILED;
      if (seen === 403) {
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
        if (!fresh) return failed();
        var imported = doc.importNode(fresh, true);
        old.replaceWith(imported);
        // Focus goes to what the press said, so a keyboard or screen-reader user is not dropped at the top of the page.
        var target = imported.querySelector(".qa-result") || imported;
        target.setAttribute("tabindex", "-1");
        target.focus({ preventScroll: true });
      });
    }).catch(failed).then(done, done);
  }

  function inPlace(win, doc) {
    doc.addEventListener("submit", function (event) {
      var form = event.target;
      if (!form.matches || !form.matches("form[data-qa-inplace]") || !win.fetch) return;
      event.preventDefault();
      submitInPlace(form, event.submitter || null, {
        FormData: win.FormData, URLSearchParams: win.URLSearchParams, DOMParser: win.DOMParser, doc: doc,
        fetch: win.fetch.bind(win)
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
    module.exports = { parseOrigins: parseOrigins, isClose: isClose, post: post, targetOrigins: targetOrigins, sectionId: sectionId, submitInPlace: submitInPlace };
  }
})(this);
