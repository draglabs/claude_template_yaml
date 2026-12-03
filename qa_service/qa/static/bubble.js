function (config) {
  /* The QA bubble. One static body, the same bytes for every project. The service wraps it as
     (body)(config), where config is that project's own {dev_origins, release_url}; this file
     holds no project name, address, key or token. It finds the service from its own src.

     Same site is "the last two labels agree". That is a stated simplification. Under a multi-label
     public suffix (co.uk, say) it can wrongly call two different registrable domains one site and
     frame the view; the browser then withholds the session cookie from the frame and sign-in in
     it fails. A project in that position must open the view as a page.

     No style element and no style attribute is written to the page: a host with a strict style-src would
     leave the bubble bare. The look is a constructable stylesheet; where that is missing, the same
     rules are set one property at a time from script.

     The decisions below are plain functions and are tested under Node. The DOM part (the panel,
     focus, the dimmed area) is not unit tested. */
  "use strict";
  var READY = "qa:ready", CLOSE = "qa:close";
  var CLOSE_DELAY_MS = 100;     // the panel is hidden at once and removed after the close message has gone

  function inList(origin, list) {
    return Array.isArray(list) && list.indexOf(origin) !== -1;
  }

  function shouldDraw(pageOrigin, cfg) {
    return !!cfg && inList(pageOrigin, cfg.dev_origins);
  }

  function sameSite(hostA, hostB) {
    var a = String(hostA).toLowerCase().split("."), b = String(hostB).toLowerCase().split(".");
    if (a.length < 2 || b.length < 2) return false;
    if (/^[0-9]+$/.test(a[a.length - 1]) || /^[0-9]+$/.test(b[b.length - 1])) return false;   // an address, not a name
    return a.slice(-2).join(".") === b.slice(-2).join(".");
  }

  function serviceOrigin(src) {
    try { return new URL(src).origin; } catch (e) { return null; }
  }

  // The second button: a plain link to the Release Manager, in the top window; null when no release is registered.
  function releaseLink(cfg) {
    var url = releaseUrl(cfg);
    return url ? { href: url, target: "_top" } : null;
  }

  function releaseUrl(cfg) {
    var url = cfg && cfg.release_url;
    return typeof url === "string" && url.indexOf("https://") === 0 ? url : null;
  }

  // The kind of message ("qa:ready" or "qa:close") when it comes from the service's origin and
  // from the frame's own window; null for anything else.
  function messageKind(event, origin, frameWindow) {
    if (!frameWindow || event.origin !== origin || event.source !== frameWindow) return null;
    return event.data === READY || event.data === CLOSE ? event.data : null;
  }

  // Focus that lands outside our own host element (the target of an event from inside a shadow
  // root is the host) has left the bubble and its panel.
  function focusEscaped(target, host) {
    return target !== host;
  }

  var RULES = {
    b: { position: "fixed", left: "16px", width: "44px", height: "44px", "border-radius": "50%",
         "box-sizing": "border-box", display: "flex", "align-items": "center", "justify-content": "center",
         background: "#1d3557", color: "#fff", font: "700 15px/1 system-ui,sans-serif",
         "text-decoration": "none", "z-index": "2147483647", "box-shadow": "0 1px 4px rgba(0,0,0,.4)",
         cursor: "pointer" },
    q: { top: "16px" },
    r: { top: "68px", "font-size": "11px" },
    dim: { position: "fixed", top: "0", right: "0", bottom: "0", left: "0", background: "rgba(0,0,0,.5)",
           "z-index": "2147483645" },
    panel: { position: "fixed", top: "0", left: "0", bottom: "0", width: "672px", "max-width": "100vw",
             background: "#fff", "z-index": "2147483646" },
    frame: { border: "0", width: "100%", height: "100%", display: "block" },
    x: { position: "absolute", top: "16px", right: "12px", width: "44px", height: "44px",
         "box-sizing": "border-box", border: "0", "border-radius": "50%", background: "#1d3557",
         color: "#fff", font: "700 22px/1 system-ui,sans-serif", cursor: "pointer" }
  };
  var RING = { outline: "3px solid #ffbf47", "outline-offset": "2px" };
  var PHONE = 600;

  function sheetText() {
    var css = "";
    Object.keys(RULES).forEach(function (name) {
      css += "." + name + "{" + Object.keys(RULES[name]).map(function (p) { return p + ":" + RULES[name][p]; }).join(";") + "}";
    });
    return css + ".b:focus-visible,.x:focus-visible{outline:3px solid #ffbf47;outline-offset:2px}" +
      "@media (max-width:" + PHONE + "px){.panel{width:100vw}}";
  }

  // True when the rules were adopted as a sheet; false when each element must carry its own.
  function adopt(win, root) {
    try {
      if (typeof win.CSSStyleSheet !== "function" || !("adoptedStyleSheets" in root)) return false;
      var sheet = new win.CSSStyleSheet();
      sheet.replaceSync(sheetText());
      root.adoptedStyleSheets = [sheet];
      return true;
    } catch (e) {
      return false;
    }
  }

  function draw(doc, win, origin, cfg) {
    var host = doc.createElement("div");
    host.setAttribute("data-qa-bubble", "");
    var root = host.attachShadow({ mode: "open" });
    var sheeted = adopt(win, root);

    function make(tag, names) {
      var el = doc.createElement(tag);
      el.className = names;
      if (!sheeted) {
        names.split(" ").forEach(function (name) {
          Object.keys(RULES[name]).forEach(function (p) { el.style.setProperty(p, RULES[name][p]); });
        });
        if (names.split(" ")[0] === "b" || names === "x") {
          el.addEventListener("focus", function () {
            Object.keys(RING).forEach(function (p) { el.style.setProperty(p, RING[p]); });
          });
          el.addEventListener("blur", function () {
            Object.keys(RING).forEach(function (p) { el.style.removeProperty(p); });
          });
        }
      }
      return el;
    }

    function link(names, text, label, href) {
      var a = make("a", names);
      a.href = href;
      a.textContent = text;
      a.setAttribute("aria-label", label);
      return a;
    }

    var bubble = link("b q", "QA", "Open the QA view", origin + "/");
    root.appendChild(bubble);
    var release = releaseLink(cfg);
    if (release) {
      var second = link("b r", "Rel", "Open the Release Manager", release.href);
      second.target = release.target;     // the Release Manager is a page of its own and is never framed
      second.rel = "noopener";
      root.appendChild(second);
    }

    var canFrame = sameSite(win.location.hostname, new URL(origin).hostname);
    var dim = null, panel = null, frame = null;

    function onMessage(event) {
      var kind = messageKind(event, origin, frame && frame.contentWindow);
      if (kind === CLOSE) close();
      else if (kind === READY) frame.focus();
    }
    function onKey(event) { if (event.key === "Escape") close(); }
    function onFocusIn(event) { if (frame && focusEscaped(event.target, host)) frame.focus(); }

    function open() {
      dim = make("div", "dim");
      dim.addEventListener("click", close);
      panel = make("div", "panel");
      panel.setAttribute("role", "dialog");
      panel.setAttribute("aria-label", "QA view");
      panel.setAttribute("aria-modal", "true");
      frame = make("iframe", "frame");
      frame.title = "QA view";
      frame.src = origin + "/?frame=1";
      var x = make("button", "x");
      x.type = "button";
      x.textContent = "×";
      x.setAttribute("aria-label", "Close the QA view");
      x.addEventListener("click", close);
      if (!sheeted && win.innerWidth <= PHONE) panel.style.setProperty("width", "100vw");
      panel.appendChild(frame);
      panel.appendChild(x);
      root.insertBefore(dim, bubble);
      root.insertBefore(panel, bubble);
      win.addEventListener("message", onMessage);
      doc.addEventListener("keydown", onKey);
      doc.addEventListener("focusin", onFocusIn);
      frame.focus();
    }

    function close() {
      if (!frame) return;
      var gone = [dim, panel];
      frame.contentWindow.postMessage(CLOSE, origin);     // the view hears it before the frame goes
      win.removeEventListener("message", onMessage);
      doc.removeEventListener("keydown", onKey);
      doc.removeEventListener("focusin", onFocusIn);
      gone.forEach(function (el) { el.style.setProperty("display", "none"); });
      dim = panel = frame = null;
      win.setTimeout(function () { gone.forEach(function (el) { root.removeChild(el); }); }, CLOSE_DELAY_MS);
      bubble.focus();
    }

    bubble.addEventListener("click", function (event) {
      if (!canFrame || event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey) return;   // the plain link opens the page
      event.preventDefault();
      if (frame) close(); else open();
    });
    bubble.addEventListener("keydown", function (event) {
      if (event.key === " ") { event.preventDefault(); bubble.click(); }
    });
    doc.body.appendChild(host);
  }

  // The script's own address is read now: document.currentScript is null once the page has moved on.
  function start(doc, win, script, cfg, drawFn) {
    var origin = serviceOrigin(script && script.src);
    if (!origin || !shouldDraw(win.location.origin, cfg)) return false;
    function go() {
      if (doc.querySelector("[data-qa-bubble]")) return;      // included twice: one bubble
      drawFn(doc, win, origin, cfg);
    }
    if (doc.body) go(); else doc.addEventListener("DOMContentLoaded", go);
    return true;
  }

  if (typeof document !== "undefined" && document.currentScript && config) {
    start(document, window, document.currentScript, config, draw);
  }
  return { inList: inList, shouldDraw: shouldDraw, sameSite: sameSite, serviceOrigin: serviceOrigin,
           releaseUrl: releaseUrl, releaseLink: releaseLink, draw: draw, messageKind: messageKind, focusEscaped: focusEscaped, start: start };
}
