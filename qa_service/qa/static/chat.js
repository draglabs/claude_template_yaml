/* The board chat (W-H5), inside the view. A bubble at the lower right opens a small panel; a question is posted to /chat with the
   conversation so far, and the answer is read as it arrives, one JSON line at a time: text pieces are added as text (never as
   markup) to a polite live region, so a screen reader reads the answer as it comes; the last line is either the answer drawn by
   the service (escaped Markdown, no link, no image), which takes the streamed text's place, or one sentence, which takes it
   instead (a refusal or an error leaves nothing that looks like an answer). The conversation lives in this page only and is gone
   on reload. Escape closes the panel and puts focus back on the bubble, and goes no further: in the bubble's window it would
   otherwise close the whole view. The panel is not part of any section, so it never holds a section back from refreshing. */
(function () {
  "use strict";
  // The most a request may carry, URL-encoded, before the service's 64 KiB form cap.
  var MAX_BODY = 60000;
  var SAID = {
    tooMany: "This conversation has reached the most messages the chat carries. Reload the page to start a new one.",
    tooBig: "This conversation is longer than the chat carries. Reload the page to start a new one.",
    refused: "You are signed out, or this page is out of date, so nothing was sent. Reload the page or sign in again.",
    error: "The chat did not answer. Send it again to ask again.",
    dropped: "The answer was cut off before it was whole. Send it again to ask again."
  };

  // The form body: the page's form token and the whole conversation with the new question, as JSON in one field.
  function buildBody(turns, question, csrf, URLSearchParamsImpl) {
    var conversation = turns.concat([{ role: "user", content: question }]);
    return new URLSearchParamsImpl({ csrf_token: csrf, conversation: JSON.stringify(conversation) }).toString();
  }

  // Whether a question may be sent now; "" when it may, else the sentence that says why not.
  function refusal(turns, question, maxTurns, body) {
    if (!String(question || "").trim()) return "Type a question first.";
    if (turns.length + 1 > maxTurns) return SAID.tooMany;
    if (body.length > MAX_BODY) return SAID.tooBig;
    return "";
  }

  // The whole lines of what has arrived, and what is left over for the next piece.
  function splitLines(buffer) {
    var parts = String(buffer).split("\n");
    return { lines: parts.slice(0, -1).filter(function (one) { return one.trim() !== ""; }), rest: parts[parts.length - 1] };
  }

  // One line read, or null when it is not one this page knows.
  function readLine(text) {
    var found;
    try { found = JSON.parse(text); } catch (e) { return null; }
    if (!found || typeof found !== "object") return null;
    if (found.t === "text" && typeof found.v === "string") return found;
    if (found.t === "done" && typeof found.html === "string") return found;
    if (found.t === "stop" && typeof found.sentence === "string") return found;
    return null;
  }

  // What to say for an answer that is not a stream of lines: the gate (403), a body too large (413), anything else.
  function sentenceFor(status) {
    if (status === 403) return SAID.refused;
    if (status === 413) return SAID.tooBig;
    return SAID.error;
  }

  function isLines(response) {
    return /^application\/x-ndjson/.test(response.headers.get("Content-Type") || "");
  }

  function start(win, doc) {
    var root = doc.querySelector("[data-qa-chat]");
    if (!root || !win.fetch || !win.TextDecoder) return;
    var panel = root.querySelector("#qa-chat-panel");
    var bubble = root.querySelector("#qa-chat-open");
    var closer = root.querySelector("[data-qa-chat-close]");
    var log = root.querySelector("#qa-chat-log");
    var form = root.querySelector("[data-qa-chat-form]");
    var box = form.querySelector("textarea");
    var button = form.querySelector("button[type=submit]");
    var maxTurns = parseInt(root.getAttribute("data-qa-max-turns"), 10) || 20;
    var turns = [];
    var busy = false;
    root.removeAttribute("hidden");

    function open() {
      panel.removeAttribute("hidden");
      bubble.setAttribute("aria-expanded", "true");
      box.focus();
    }
    function close() {
      panel.setAttribute("hidden", "");
      bubble.setAttribute("aria-expanded", "false");
      bubble.focus();
    }
    bubble.addEventListener("click", function () { if (panel.hasAttribute("hidden")) open(); else close(); });
    closer.addEventListener("click", close);
    root.addEventListener("keydown", function (event) {
      if (event.key !== "Escape" || panel.hasAttribute("hidden")) return;
      event.stopPropagation();
      event.preventDefault();
      close();
    });

    function turn(who, className) {
      var item = doc.createElement("div");
      item.className = "qa-chat-turn";
      var label = doc.createElement("span");
      label.className = "qa-chat-who";
      label.textContent = who;
      var body = doc.createElement("div");
      body.className = className;
      item.appendChild(label);
      item.appendChild(body);
      log.appendChild(item);
      log.scrollTop = log.scrollHeight;
      return body;
    }
    function say(place, sentence) {
      var note = doc.createElement("p");
      note.className = "qa-chat-said";
      note.textContent = sentence;
      place.replaceWith(note);
      log.scrollTop = log.scrollHeight;
    }
    function drawn(place, html) {
      var fresh = new win.DOMParser().parseFromString(html, "text/html").body.firstElementChild;
      if (!fresh) return false;
      place.replaceWith(doc.importNode(fresh, true));
      log.scrollTop = log.scrollHeight;
      return true;
    }

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      if (busy) return;
      var question = box.value;
      var csrf = form.querySelector("input[name=csrf_token]").value;
      var body = buildBody(turns, question, csrf, win.URLSearchParams);
      var no = refusal(turns, question, maxTurns, body);
      if (no) {
        say(turn("Chat", "qa-chat-streaming"), no);
        return;
      }
      busy = true;
      button.disabled = true;
      turn("You", "qa-chat-asked").textContent = question;
      box.value = "";
      var place = turn("Chat", "qa-chat-streaming");
      var words = "";
      var ended = false;
      var finish = function (line) {
        ended = true;
        if (line.t === "done" && drawn(place, line.html)) {
          turns.push({ role: "user", content: question }, { role: "assistant", content: words });
        } else {
          say(place, line.t === "stop" ? line.sentence : SAID.error);
        }
      };
      win.fetch(form.getAttribute("action"), {
        method: "POST", credentials: "same-origin", body: body,
        headers: { "Content-Type": "application/x-www-form-urlencoded" }
      }).then(function (response) {
        if (!isLines(response) || !response.body) {
          ended = true;
          say(place, sentenceFor(response.status));
          return undefined;
        }
        var reader = response.body.getReader();
        var decoder = new win.TextDecoder();
        var buffer = "";
        var pump = function () {
          return reader.read().then(function (chunk) {
            if (chunk.done) return undefined;
            var split = splitLines(buffer + decoder.decode(chunk.value, { stream: true }));
            buffer = split.rest;
            split.lines.forEach(function (text) {
              var line = readLine(text);
              if (!line || ended) return;
              if (line.t === "text") {
                words += line.v;
                place.appendChild(doc.createTextNode(line.v));
                log.scrollTop = log.scrollHeight;
              } else {
                finish(line);
              }
            });
            return pump();
          });
        };
        return pump();
      }).catch(function () {
        if (!ended) { ended = true; say(place, words ? SAID.dropped : SAID.error); }
      }).then(function () {
        if (!ended) say(place, words ? SAID.dropped : SAID.error);
        busy = false;
        button.disabled = false;
      });
    });
  }

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { start(window, document); });
    else start(window, document);
  }
  if (typeof module === "object" && module.exports) {
    module.exports = { buildBody: buildBody, refusal: refusal, splitLines: splitLines, readLine: readLine, sentenceFor: sentenceFor,
                       MAX_BODY: MAX_BODY };
  }
})();
