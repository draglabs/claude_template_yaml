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

  // The form as a urlencoded body: the service reads nothing else.
  function encode(form, win) {
    return new win.URLSearchParams(new win.FormData(form)).toString();
  }

  function inPlace(win, doc) {
    doc.addEventListener("submit", function (event) {
      var form = event.target;
      if (!form.matches || !form.matches("form[data-qa-inplace]") || !win.fetch) return;
      event.preventDefault();
      // Whatever goes wrong, the page is reloaded and never the form posted again: the press may have gone through.
      var reload = function () { win.location.reload(); };
      win.fetch(form.action, {
        method: "POST", credentials: "same-origin", body: encode(form, win),
        headers: { "Content-Type": "application/x-www-form-urlencoded", "X-Qa-Block": "1" }
      }).then(function (response) {
        return response.text().then(function (html) {
          var id = response.ok ? sectionId(html) : "";
          var old = id ? doc.getElementById(id) : null;
          if (!old) return reload();
          var fresh = new win.DOMParser().parseFromString(html, "text/html").body.firstElementChild;
          if (!fresh) return reload();
          old.replaceWith(doc.importNode(fresh, true));
        });
      }).catch(reload);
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
    module.exports = { parseOrigins: parseOrigins, isClose: isClose, post: post, targetOrigins: targetOrigins, sectionId: sectionId };
  }
})(this);
