function (config) {
  /* The QA bubble. One static body, the same bytes for every project. The service wraps it as
     (body)(config), where config is that project's own {dev_origins, release_url}; this file
     holds no project name, address, key or token. It finds the service from its own src.

     Same site is "the last two labels agree". That is a stated simplification: it is wrong for
     suffixes such as co.uk, and the fallback there is the plain page, which is safe.

     The decisions below are plain functions and are tested under Node. The DOM part (the panel,
     focus, the dimmed area) is not unit tested. */
  "use strict";
  var READY = "qa:ready", CLOSE = "qa:close";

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

  var CSS = ".b{position:fixed;left:16px;width:44px;height:44px;border-radius:50%;box-sizing:border-box;" +
    "display:flex;align-items:center;justify-content:center;background:#1d3557;color:#fff;" +
    "font:700 15px/1 system-ui,sans-serif;text-decoration:none;z-index:2147483647;" +
    "box-shadow:0 1px 4px rgba(0,0,0,.4);cursor:pointer}" +
    ".b:focus-visible{outline:3px solid #ffbf47;outline-offset:2px}" +
    ".q{top:16px}.r{top:68px;font-size:11px}" +
    ".dim{position:fixed;top:0;right:0;bottom:0;left:0;background:rgba(0,0,0,.5);z-index:2147483645}" +
    ".panel{position:fixed;top:0;left:0;bottom:0;width:42rem;max-width:100vw;background:#fff;z-index:2147483646}" +
    "@media (max-width:600px){.panel{width:100vw}}" +
    "iframe{border:0;width:100%;height:100%;display:block}";

  function link(doc, cls, text, label, href) {
    var a = doc.createElement("a");
    a.className = "b " + cls;
    a.href = href;
    a.textContent = text;
    a.setAttribute("aria-label", label);
    return a;
  }

  function draw(doc, win, origin, cfg) {
    var host = doc.createElement("div");
    var root = host.attachShadow({ mode: "open" });
    var style = doc.createElement("style");
    style.textContent = CSS;
    root.appendChild(style);
    var bubble = link(doc, "q", "QA", "Open the QA view", origin + "/");
    root.appendChild(bubble);
    var release = releaseUrl(cfg);
    if (release) root.appendChild(link(doc, "r", "Rel", "Open the Release Manager", release));

    var canFrame = sameSite(win.location.hostname, new URL(origin).hostname);
    var dim = null, panel = null, frame = null;

    function onMessage(event) {
      var kind = messageKind(event, origin, frame && frame.contentWindow);
      if (kind === CLOSE) close();
      else if (kind === READY) frame.focus();
    }
    function onKey(event) { if (event.key === "Escape") close(); }

    function open() {
      dim = doc.createElement("div");
      dim.className = "dim";
      dim.addEventListener("click", close);
      panel = doc.createElement("div");
      panel.className = "panel";
      frame = doc.createElement("iframe");
      frame.title = "QA view";
      frame.src = origin + "/?frame=1";
      panel.appendChild(frame);
      root.insertBefore(dim, bubble);
      root.insertBefore(panel, bubble);
      win.addEventListener("message", onMessage);
      doc.addEventListener("keydown", onKey);
      frame.focus();
    }

    function close() {
      if (!frame) return;
      frame.contentWindow.postMessage(CLOSE, origin);      // the view is told; the page removes it
      win.removeEventListener("message", onMessage);
      doc.removeEventListener("keydown", onKey);
      root.removeChild(dim);
      root.removeChild(panel);
      dim = panel = frame = null;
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

  function start() {
    var origin = serviceOrigin(document.currentScript.src);
    if (origin && shouldDraw(window.location.origin, config)) draw(document, window, origin, config);
  }

  if (typeof document !== "undefined" && document.currentScript && config) start();
  return { inList: inList, shouldDraw: shouldDraw, sameSite: sameSite, serviceOrigin: serviceOrigin,
           releaseUrl: releaseUrl, messageKind: messageKind };
}
