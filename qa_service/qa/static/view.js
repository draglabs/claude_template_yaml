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
  // W-J9: what to do is said too: look before pressing again, as the button is back and nothing is sent again by itself.
  var NOT_KNOWN = "it is not known whether it was sent: the request may have gone through, or not. Nothing on this page was changed. ";
  var LOOK_FIRST = " or sign in again, then look at where things stand before you press again.";
  // On a card there is no box (its press carries no typed text: with text, the card opens instead): the same note without that sentence.
  var NO_BOX = "Reload the page";
  function noteOf(kind, onCard) {
    var first = onCard ? NO_BOX : TYPED;
    return {
      refused: "You are signed out, or this form is out of date (or this person may not press here). NOTHING WAS SENT. " + first
        + ", then sign in again and send it again.",
      none: "No answer came back (the connection failed or it took too long), so " + NOT_KNOWN + first + LOOK_FIRST,
      unreadable: "An answer came back that this page cannot read, so " + NOT_KNOWN + first + LOOK_FIRST,
      error: "The service answered with an error, so " + NOT_KNOWN + first + LOOK_FIRST
    }[kind];
  }
  // The front's own answers when the service did not answer in time or at all (the service itself never gives them to these posts).
  var GATEWAY = [502, 503, 504];
  function failureOf(status, ok) {
    if (status === 403) return "refused";
    if (!status || GATEWAY.indexOf(status) !== -1) return "none";
    return ok ? "unreadable" : "error";
  }

  // The way back in, in a new tab: this page, and what is typed in it, stays.
  function signInLink(doc) {
    var link = doc.createElement("a");
    link.setAttribute("href", "/signin");
    link.setAttribute("target", "_blank");
    link.setAttribute("rel", "noopener");
    link.textContent = " Sign in again (opens in a new tab).";
    return link;
  }

  // Whether the page is shown in the bubble's panel: its own requests keep the marker.
  function framed(win) { return /(^|[?&])frame=1(&|$)/.test(win.location.search); }

  // W-J6: the phase the page is narrowed to, as the service drew it (only ever a kept goal's id; never what an address asked for):
  // "&phase=<id>" for the page's own asks, so the poll, the fragment and a block drawn again are of the same narrowed board.
  function phaseQuery(doc) {
    var el = doc.querySelectorAll("#qa-refresh")[0];
    var id = el ? el.getAttribute("data-qa-phase") : "";
    return id ? "&phase=" + encodeURIComponent(id) : "";
  }

  // W-J23: the lanes' filter the page draws (#qa-refresh's data-qa-tags: the choice as the service found it holds, then as a button set
  // it), or null where none is drawn (the switch off, the bubble's window): the page then writes its addresses and asks as before.
  function tagsDrawn(doc) {
    var el = doc.querySelectorAll("#qa-refresh")[0];
    return el && el.hasAttribute("data-qa-tags") ? el.getAttribute("data-qa-tags") : null;
  }
  // "&tags=<choice>" for the page's own asks (the poll, the fragment), "" with no choice.
  function tagsQuery(doc) {
    var value = tagsDrawn(doc);
    return value ? "&tags=" + encodeURIComponent(value) : "";
  }
  // An address of the page with the filter as drawn now in place of any it had (none, for no choice), its marks left readable as the
  // service writes them (tabs.address). Unchanged where no filter is drawn.
  function withTags(doc, href) {
    var value = tagsDrawn(doc);
    if (value === null || typeof href !== "string") return href;
    var hash = href.indexOf("#");
    var head = hash >= 0 ? href.slice(0, hash) : href, tail = hash >= 0 ? href.slice(hash) : "";
    var mark = head.indexOf("?");
    var pairs = (mark >= 0 ? head.slice(mark + 1).split("&") : []).filter(function (one) { return one && one.split("=")[0] !== "tags"; });
    if (value) pairs.push("tags=" + encodeURIComponent(value).replace(/%3A/g, ":").replace(/%3B/g, ";").replace(/%2C/g, ","));
    return (mark >= 0 ? head.slice(0, mark) : head) + (pairs.length ? "?" + pairs.join("&") : "") + tail;
  }

  // A choice (as data-qa-tags holds it: `<lane>:<token>,<token>;<lane>:...`) with one lane's tag switched: taken out if it is in it,
  // else added. `which`: a button's data-qa-lane-tag, "<lane> <token>". The service writes the choice in its own order at the next draw.
  function tagSwitched(choice, which) {
    var space = which.indexOf(" "), lane = which.slice(0, space), token = which.slice(space + 1), found = false;
    var parts = (choice ? choice.split(";") : []).map(function (part) {
      var colon = part.indexOf(":");
      if (colon < 0 || part.slice(0, colon) !== lane) return part;
      found = true;
      var tokens = part.slice(colon + 1).split(",").filter(Boolean);
      var at = tokens.indexOf(token);
      if (at >= 0) tokens.splice(at, 1); else tokens.push(token);
      return tokens.length ? lane + ":" + tokens.join(",") : "";
    }).filter(Boolean);
    if (!found) parts.push(lane + ":" + token);
    return parts.join(";");
  }

  // Whether an answer to one of the page's own asks says he is signed out: a 401, or the redirect to the sign-in page, followed.
  function saysSignedOut(response) {
    return response.status === 401 || (Boolean(response.redirected) && /\/signin([?#]|$)/.test(String(response.url || "")));
  }

  // A form with a request in flight: a second submit is ignored, so nothing is sent twice.
  var inFlight = new WeakSet();
  function markInFlight(form) { inFlight.add(form); }
  // Whether a press or a note of this unit (or section) is on its way.
  // A board of lanes (W-J5) holds no form: a card's Start or Accept is a button of its section's form (form=...), and that card's
  // press is on its way while that form is.
  function sendingIn(el) {
    if (!el) return false;
    if (list(el.querySelectorAll("form")).some(function (form) { return inFlight.has(form); })) return true;
    var doc = el.ownerDocument;
    return Boolean(doc && doc.getElementById) && list(el.querySelectorAll("button[form]")).some(function (one) {
      var form = doc.getElementById(one.getAttribute("form"));
      return Boolean(form) && inFlight.has(form);
    });
  }

  // The buttons a request on its way turns off. The function it returns turns back on exactly those: one that was off stays off.
  function turnOff(buttons) {
    var off = buttons.filter(function (one) { return !one.disabled; });
    off.forEach(function (one) { one.disabled = true; });
    return function () { off.forEach(function (one) { one.disabled = false; }); };
  }

  // W-J9: a press on its way says so. From the press until the service answers, a line after the row of buttons names the pressed
  // button and says it is on its way. A screen reader is told once, politely: through the page's live line while the page asks (`say`),
  // else by this line itself, which is put in the page empty and given its words a moment later (a polite
  // region that arrives with its words is often not read). Nothing here knows the section's markup: it takes the form and the pressed
  // button, so a lane's card uses it as it is. `end(failed)`: the line goes, the live line is cleared if it still says it, and after a
  // failure the focus goes back to the pressed button, enabled again by then, when it was left nowhere.
  // How long a form post the browser follows (Run it again) keeps its button off when no page comes: past any answer of the service's.
  var RERUN_BACK_MS = 30000;
  var ON_ITS_WAY = "\u201c%s\u201d is on its way to this service. This section will show what it did when the service answers.";
  function showSending(form, submitter, deps) {
    var doc = deps.doc;
    var button = submitter || list(form.querySelectorAll("button")).filter(function (one) { return one.type === "submit"; })[0] || null;
    var label = button ? String(button.textContent).replace(/\s+/g, " ").trim() : "";
    var words = ON_ITS_WAY.replace("%s", function () { return label || "This"; });      // as it is: a "$&" in a name is no pattern
    var line = doc.createElement("p");
    line.className = "qa-pressed";                 // read as the section's other status lines are
    line.setAttribute("data-qa-sending", "");
    var row = button && button.parentNode !== form && form.contains(button.parentNode) ? button.parentNode : button;
    if (row && row.parentNode) insertAfter(row.parentNode, line, row); else form.appendChild(line);
    if (deps.say) {
      line.textContent = words;
      deps.say(words);
    } else {
      line.setAttribute("role", "status");
      deps.later(function () { if (line.parentNode) line.textContent = words; }, 0);
    }
    return {
      end: function (failed) {
        line.remove();
        if (deps.unsay) deps.unsay(words);
        var active = doc.activeElement;
        if (failed && button && !button.disabled && doc.contains(button) && (!active || active === doc.body)) button.focus({ preventScroll: true });
      }
    };
  }

  // Posts the form with fetch and puts the one section that comes back in the old one's place. The buttons of every form of the
  // section are off while the request is out: its answer draws the whole section, so a second post from it meanwhile (a draft deleted
  // while Notify is sending it) would be answered about a state the first is changing. Whatever goes wrong, the form is not posted
  // again (the press may have gone through) and nothing typed is lost: the section says so (once: the note of an earlier failure
  // goes), and for a refusal by sign-in offers the way back in, in a new tab.
  function submitInPlace(form, submitter, deps) {
    if (inFlight.has(form)) return undefined;
    var doc = deps.doc;
    var section = form.closest(".qa-acts");
    var seen = 0;
    var failure = null;
    var failed = function (kind) {
      failure = kind;
      // W-J16 (a): pressed from a card at wide width, said on the card, where he pressed (its section is not shown there).
      var part = deps.where ? deps.where(submitter) : null;
      var at = part || section;
      if (!at) return;
      list((section || at).querySelectorAll("[data-qa-failed]")).concat(part ? list(part.querySelectorAll("[data-qa-failed]")) : [])
        .forEach(function (one) { one.remove(); });
      var note = doc.createElement("p");
      note.className = part ? "qa-card-said" : "qa-result";
      note.setAttribute("role", "alert");
      note.setAttribute("data-qa-failed", "");
      note.textContent = noteOf(kind, Boolean(part));
      if (kind === "refused") note.appendChild(signInLink(doc));
      at.prepend(note);
    };
    var request = requestFor(form, submitter, deps);
    inFlight.add(form);
    // With them, the buttons that belong to one of those forms from outside it (form=...): the ticket's card on the board (W-J5).
    var within = section || form;
    var ids = list(within.querySelectorAll("form")).concat([form]).map(function (one) { return one.getAttribute("id"); }).filter(Boolean);
    var giveBack = turnOff(list(within.querySelectorAll("button")).filter(function (one) { return one.closest("form"); })
      .concat(list(ids.length && doc.querySelectorAll ? doc.querySelectorAll("button") : []).filter(function (one) {
        return ids.indexOf(one.getAttribute("form")) !== -1 && !within.contains(one);
      })));
    var shown = deps.sending ? deps.sending(form, submitter) : null;      // W-J9: it says it is on its way
    var done = function () {
      inFlight.delete(form);
      giveBack();
      if (shown) shown.end(Boolean(failure));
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
        if (!fresh) return failed(failureOf(seen, response.ok));
        // A note kept as a draft from the section of a ticket that has left is said in that section (W-H7 fix 3).
        if (deps.elsewhere && deps.elsewhere(form, fresh)) return undefined;
        if (deps.away && deps.away(form, submitter, fresh)) return undefined;      // W-J5 fix-1: said where he pressed (F3)
        var imported = doc.importNode(fresh, true);
        old.replaceWith(imported);
        if (deps.watch && imported.hasAttribute && imported.hasAttribute("data-qa-pending")) deps.watch();
        // Focus goes to what the press said, so a keyboard or screen-reader user is not dropped at the top of the page.
        var target = imported.querySelector(".qa-result") || imported;
        target.setAttribute("tabindex", "-1");
        target.focus({ preventScroll: true });
        cardActs(doc, imported, submitter);        // W-J5: the card shows the press too; pressed from the card, the focus is there
      });
    }).catch(function () { failed(seen === 403 ? "refused" : seen && GATEWAY.indexOf(seen) === -1 ? "unreadable" : "none"); }).then(done, done);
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
    if (old && old.textContent === text) return;          // W-J13: the same line is left as it is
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

  // Where the focus rests when a section drawn again has no sentence to put it on: the heading of the section's ticket (its title,
  // made focusable by script and marked, so the refresh knows the focus is resting there and not doing something: holdsHim), else the
  // section itself. Never scrolled to: he is already there.
  function restOnTitle(section) {
    var ticket = section.closest ? section.closest("article") : null;
    var title = (ticket && ticket.querySelector("h3")) || section;
    if (!title.focus || !title.setAttribute) return;
    title.setAttribute("tabindex", "-1");
    if (title !== section) title.setAttribute("data-qa-rest", "");
    title.focus({ preventScroll: true });
  }

  // W-J13: what the service answered for a section is what is drawn: the section the watch drew from this very answer is left as it
  // is, nothing in it rebuilt (the held watch asks every 10 seconds). Any other answer is drawn as before (W-H7: a still-held block that
  // changed is drawn again).
  var answeredWith = typeof WeakMap === "function" ? new WeakMap() : null;
  function drawnAlready(old, html) { return Boolean(answeredWith) && answeredWith.get(old) === html; }

  // Asks for each pending section and swaps in its new HTML; the number still pending afterwards.
  function refreshPressed(deps) {
    var doc = deps.doc;
    var waiting = pendingSections(doc).filter(deps.only || function () { return true; });     // `only`: one section (W-H7 fix 4)
    if (!waiting.length) return Promise.resolve(0);
    return Promise.all(waiting.map(function (old) {
      var key = String(old.id).replace(/^acts-/, "");
      return deps.fetch(deps.sectionUrl(key, isHeld(old)), { method: "GET", credentials: "same-origin" }).then(function (response) {
        if (deps.signedOut && deps.signedOut(response)) return 1;      // W-H7: the page stops asking altogether
        if (!response.ok) return 1;
        return response.text().then(function (html) {
          var fresh = sectionId(html) === old.id ? new deps.DOMParser().parseFromString(html, "text/html").body.firstElementChild : null;
          if (!fresh) return 1;
          if (drawnAlready(old, html)) return old.hasAttribute("data-qa-pending") ? 1 : 0;      // W-J13: nothing to draw
          if (busy(old)) return 1;
          // Where focus was before the swap: in the replaced section, or nowhere (the page itself), it goes to the new result
          // sentence, so how it ended is heard; in a field, button or link of any other section it is left where he put it.
          // Ruled 2026-12-10: the new section has no result sentence (it was said once) and the focus was inside the old one: it goes
          // to the section's heading (restOnTitle), never to the page.
          var active = doc.activeElement;
          var inside = Boolean(active && active !== doc.body && old.contains && old.contains(active));
          var follow = !active || active === doc.body || inside;
          var imported = doc.importNode(fresh, true);
          old.replaceWith(imported);
          if (answeredWith) answeredWith.set(imported, html);
          cardActs(doc, imported, null);
          var said = follow && imported.querySelector ? imported.querySelector(".qa-result") : null;
          if (said && said.focus) { said.setAttribute("tabindex", "-1"); said.focus({ preventScroll: true }); }
          else if (inside) restOnTitle(imported);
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
    history.replaceState(null, "", withTags(doc, link.getAttribute("href")));
    return true;
  }

  // --- W-H7: the open view keeps itself current (a page that is not the view has no #qa-refresh, and none of this runs there) ---
  // While the page is in front it asks the service for the view's version, on the period the service names in #qa-refresh. When the
  // version moved it fetches the board part of the view (/view/board: the service's own rendering, never one of this script's) and
  // draws what differs, in place. Each unit ([data-qa-unit]: a ticket's article, the New Ticket box, the notes on tickets no longer
  // waiting) and its block of notes and buttons carry a print, "<without ages>.<whole>": the first half moving is a change, the second
  // alone only an age. A unit he is in (busy, with a focused notes box counting, or holding the focus) is never drawn under him: it is
  // marked, and drawn when he leaves it or asks. A block that holds a press the board did not answer is left to the held watch.

  var SHOW_NEWER = "Show the newer state";
  // How far above the foot bar the focused element is brought when the bar grew over it.
  var BAR_GAP_PX = 8;
  var GONE = " is no longer waiting for you. What you typed is still in the box: Save note keeps it as a draft, shown under \"Notes on "
    + "tickets that are no longer waiting\" beside the New Ticket box, from where Notify the team can still send it to the ticket.";
  // W-J12: a team round's section that left. Its draft is never sent from the notes no longer waiting (only deleted there), and where
  // it is shown depends on where the ticket went: the service's answer to Save note or Notify the team says it.
  var GONE_TEAM = " can no longer be sent a note from here: it has moved on the board. What you typed is still in the box: Save note or "
    + "Notify the team keeps it as a draft, sends nothing, and says where the draft is shown.";
  var KEPT = "The newer state of this ticket has no box to put what you typed back in, so it is here: copy it before you reload.";
  var SIGNED_OUT = "You have been signed out, so this page has stopped looking for changes. What you typed is still on this page. Sign in "
    + "again in the new tab the link opens; the forms on this page will not send after that, so copy what you typed into the view there.";
  // While the page does not ask (signed out, the service not answering, the page not in front), no line says how long
  // ago the board was heard from or read: each such line says, without a clock, that what is shown may be old (W-H7 fix 3).
  // W-J7: a halt (signed out, an earlier version answered) is said ONCE, in the foot bar: it is the live region, it carries the sign-in
  // link, it stays (`keep`) and it is in view wherever he has scrolled. The line under the heading is covered as every line with an
  // age is (READ_STOPPED) and does not say the halt a second time.
  // An answer with no mark of the lanes is an earlier version's (the service was put back to one under this page): it has no board to
  // draw. Nothing of it is drawn; the page says to reload, once, and stops asking.
  var OLDER_SERVICE = "This service was put back to an earlier version, which this page cannot draw: reload this page. Until then it no "
    + "longer looks for changes by itself.";
  // Hidden it does not ask, and says only that; "asking again" is said from coming back until the first answer (W-H7 fix 4).
  // Both are short enough to take one line wherever the service's own heard sentence does, so the lines under it do not move.
  var STOPPED_HIDDEN = "Not asking while hidden: this may be old.";
  var ASKING_AGAIN = "Asking again: this may be old for a moment.";
  // No longer than the words they cover, so covering them wraps no line and moves nothing below.
  var READ_STOPPED = "Read earlier; may be old.";
  var AS_OF_STOPPED = ", as of some time ago.";
  var SHOW_ORPHANS = "Show Notes on tickets that are no longer waiting";
  var NOTE_IS_KEPT = "The note is kept under Notes on tickets that are no longer waiting, on the %s tab.";
  var NO_SERVICE = "This page could not reach this service just now, so what it shows may be out of date. It will ask again in %s seconds.";
  // Said once in the live line when a state begins, and once when it ends (W-H7 fix 1): the line under the heading shows it meanwhile.
  var SERVICE_LOST = "This page cannot reach this service just now. It keeps trying, and will say when it can again.";
  var SERVICE_BACK = "This page reaches this service again.";
  var BOARD_LOST = "The board has stopped answering. This page keeps asking, and will say when it answers again.";
  var BOARD_BACK = "The board is answering again.";
  // What is held back now, never a past claim: the foot bar's one sentence, and the end of a draw's announcement.
  function heldWords(n, bare) {
    return (bare ? n : n + (n === 1 ? " ticket" : " tickets")) + (n === 1 ? " is held back while you are in it" : " are held back while you are in them");
  }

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
  // A unit held back is marked on itself (data-qa-newer): no line is put in it, so marking and releasing move nothing in it. The foot
  // bar says how many are, with the one button that draws them. A ticket that left says so in a sentence after its block (markGone).
  function removeMark(unit) {
    unit.removeAttribute("data-qa-newer");
    list(unit.children).forEach(function (one) { if (one.hasAttribute("data-qa-gone-note")) one.remove(); });
  }
  function insertAfter(parent, node, after) { parent.insertBefore(node, after ? after.nextSibling : parent.firstChild); }
  function heldPress(acts) { return Boolean(acts) && acts.getAttribute("data-qa-pending") === "held"; }

  // Whether he is in this unit: busy in its block (text, a focused notes box, something in flight, an opener open), or the focus is
  // anywhere in it (a link, a button, an open opener's summary): drawing it again would drop that focus. Focus resting on a result
  // sentence, or on the block itself, where a press or a note puts it, or where the page put it to rest ([data-qa-rest]: a section's
  // heading, a card's answer, W-J13), is not doing something (W-H4's rule), nor is focus on the summary
  // of a closed opener (W-H7 fix 4): closing it releases the unit. A unit drawn again gets the focus back on the same sentence or
  // summary (drawUnit); one that goes instead (it left, moved tabs, or left the Archive) hands the focus on (handOn).
  function holdsHim(unit, doc) {
    var acts = actsOf(unit);
    var active = doc.activeElement;
    // A section of a ticket that left, now saying where its note was kept: kept while he is anywhere in it, sentence included.
    if (unit.hasAttribute("data-qa-saved")) return Boolean(active && active !== doc.body && unit.contains(active));
    if (unit.hasAttribute("data-qa-open-card")) return true;          // W-J5: the open card's section is not drawn under him
    // A board with a card's press on its way is not drawn under the press, wherever the focus is (the pressed button, turned off,
    // loses it): the card stays off with its "on its way" line, as a section with a press on its way stays as it is (W-J9).
    if (unit.hasAttribute("data-qa-board") && sendingIn(unit)) return true;
    // W-J24: nor is focus on a lane's name: it only shows the name's tooltip, and the board drawn again puts it back (restOnCard).
    var resting = Boolean(active && (active === acts || (active.matches && active.matches(".qa-result, [data-qa-rest], " + LANE_NAME)) || closedSummary(active)));
    return Boolean(acts && busy(acts, { focus: true })) || Boolean(active && active !== doc.body && !resting && unit.contains(active));
  }

  // A unit that is about to go while the focus rests in it hands the focus on, so it is not dropped to the page: to the title link of
  // the unit after it (which takes its place on screen), else of the one before it, else to `home` (the link of the tab on view).
  function handOn(unit, doc, home) {
    var active = doc.activeElement;
    if (!active || active === doc.body || !unit.contains(active) || !unit.parentNode) return;
    var peers = list(unit.parentNode.children);
    var at = peers.indexOf(unit);
    var titled = function (one) { return one.querySelector("h3 a"); };
    var after = peers.slice(at + 1).map(titled).filter(Boolean)[0];
    var target = after || peers.slice(0, at).map(titled).filter(Boolean).slice(-1)[0] || home;
    if (target && target.focus) target.focus({ preventScroll: target === after });
  }

  function tabOnView(doc) {
    return linksOf(doc).filter(function (one) { return one.getAttribute("aria-current") === "page"; })[0] || null;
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

  // The units held back now (marked with a newer state, not a ticket that left).
  function heldUnits(doc) {
    return list(doc.querySelectorAll("[data-qa-unit]")).filter(function (one) { return one.hasAttribute("data-qa-newer"); });
  }

  function mark(unit) {
    removeMark(unit);
    unit.setAttribute("data-qa-newer", "");
  }

  function markGone(unit, doc) {
    var named = unit.querySelector("h3 a");
    removeMark(unit);
    unit.setAttribute("data-qa-gone", "");
    var note = doc.createElement("p");
    note.className = "qa-newer qa-problem";
    note.setAttribute("data-qa-gone-note", "");
    note.textContent = (named ? named.textContent : "This ticket") + (unit.hasAttribute("data-qa-team") ? GONE_TEAM : GONE);
    unit.appendChild(note);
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
    if (keepBlock || !heldPress(oldActs) || !freshActs || heldPress(freshActs) || !ctx.held.over()) return;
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
      if (!blockChanged || heldPress(oldActs) || sendingIn(oldActs)) return old;
      var whole = doc.importNode(fresh, true);
      var restingWhole = keepSentences(old, whole, doc);
      old.replaceWith(whole);
      restFocus(whole, restingWhole);
      placed(whole, ctx);
      return whole;
    }
    if (printOf(old).whole !== printOf(fresh).whole) {
      var onTitle = doc.activeElement;
      var rested = Boolean(onTitle && onTitle.matches && onTitle.matches("h3[data-qa-rest]") && old.contains(onTitle));
      var onCard = old.hasAttribute("data-qa-board") ? restingOnCard(onTitle, old) : null;      // W-J13
      var tips = old.hasAttribute("data-qa-board") ? tipsOf(old) : null;                         // W-J24
      list(old.childNodes).forEach(function (child) { if (child !== oldActs) old.removeChild(child); });
      var head = doc.importNode(fresh, true);
      var headActs = actsOf(head);
      var before = true;
      list(head.childNodes).forEach(function (child) {
        if (child === headActs) { before = false; return; }
        if (before && oldActs) old.insertBefore(child, oldActs); else old.appendChild(child);
      });
      ["class", "data-qa-fp"].forEach(function (name) { old.setAttribute(name, fresh.getAttribute(name) || ""); });
      if (rested) restOnTitle(oldActs || old);            // the heading he rested on was drawn again: the focus is on the new one
      if (tips) tipsBack(old, tips);
      if (onCard) restOnCard(old, onCard, doc, ctx);
    }
    if (blockChanged && !heldPress(oldActs) && !sendingIn(oldActs)) {
      var block = doc.importNode(freshActs, true);
      var resting = keepSentences(oldActs, block, doc);
      oldActs.replaceWith(block);
      cardActs(doc, block, null);
      restFocus(block, resting);
      placed(block, ctx);
    }
    return old;
  }

  // A unit that is a ticket's section, not a tab's board of lanes: what a draw counts as arrived, left or changed (the cards are counted
  // apart, where they are shown: laneCounts).
  // W-J12: an Ask the team section is shown nowhere but as the open card's panel (in the stack it is not drawn): never said there either.
  function isTicket(unit) { return !unit.hasAttribute("data-qa-board") && unit.getAttribute("data-qa-team") !== "ask"; }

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
      if (changed && sendingIn(old)) {
        // W-J9: a press of it is on its way: kept for when it answers (release draws it then), and not said to be held back.
        if (!(key in ctx.markedActs) && oldActs) ctx.markedActs[key] = printOf(oldActs).whole;
        ctx.newer[key] = fresh;
        if (old.hasAttribute("data-qa-board")) ctx.flown[key] = true;
      } else if (changed) {
        if (!ctx.newer[key] || gone) result.held += 1;
        if (!(key in ctx.markedActs) && oldActs) ctx.markedActs[key] = printOf(oldActs).whole;
        ctx.newer[key] = fresh;
        mark(old);
      }
      return old;
    }
    if (changed && isTicket(old)) result.changed += 1;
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
      } else if (key !== null && ctx.page[key] && holdsHim(ctx.page[key], doc)) {
        return;                       // the ticket moved tabs while he is in it: it stays where he is until he leaves it
      } else {
        at = doc.importNode(one, true);
        insertAfter(old, at, cursor);
        if (key !== null && !ctx.page[key] && isTicket(at)) result.arrived += 1;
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
      if (!holdsHim(one, doc)) { handOn(one, doc, tabOnView(doc)); one.remove(); delete ctx.newer[key]; if (!moved && !one.hasAttribute("data-qa-gone") && isTicket(one)) result.left += 1; return; }
      kept += 1;
      if (moved) {
        if (!ctx.newer[key]) result.held += 1;
        ctx.newer[key] = everywhere[key];
        ctx.elsewhere[key] = true;             // drawn where he is when he leaves it; the ask after that puts it in its own tab
        mark(one);
        return;
      }
      if (!one.hasAttribute("data-qa-gone")) { if (isTicket(one)) result.left += 1; markGone(one, doc); }
    });
    return kept;
  }

  function tabLabel(doc, id) {
    var link = linksOf(doc).filter(function (one) { return one.getAttribute("data-qa-tab") === id; })[0];
    return link ? String(link.childNodes[0] ? link.childNodes[0].textContent : link.textContent).trim() : "";
  }

  function currentTab(doc) {
    var link = tabOnView(doc);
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

  // After a draw, what was measured (anchorOf) is put back where it was: itself, or the summary that has the focus in its place.
  function keepPlace(anchor, doc, ctx, win) {
    var anchored = anchor && (doc.contains(anchor.el) ? anchor.el : ctx.moved && ctx.moved.from === anchor.el ? ctx.moved.to : null);
    ctx.moved = null;
    if (!anchored || !win.scrollBy) return;
    var moved = anchored.getBoundingClientRect().top - anchor.top;
    if (moved) win.scrollBy(0, moved);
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
      unitsIn(made).forEach(function (one) { if (!ctx.page[keyOf(one)] && isTicket(one)) result.arrived += 1; });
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
        if (win.history && win.history.replaceState) win.history.replaceState(null, "", withTags(doc, landing.getAttribute("href")));
        // W-J6: on a narrowed page the tabs are the phase's, so the line is said of the phase (the whole board may have one waiting there)
        result.landed = wasNamed + " has no ticket waiting " + (phaseQuery(doc) ? "in this phase " : "") + "now, so this is " + tabLabel(doc, landing.getAttribute("data-qa-tab")) + ".";
      }
    }
    keepPlace(anchor, doc, ctx, win);
    return result;
  }

  // A unit he has left is drawn now from the newer copy kept for it; a ticket that had left, and that he has left, goes. A tab kept only
  // for him goes when its last unit has (and the page shows the tab the service would open, if that one was on view).
  function release(doc, ctx, win) {
    // W-J5 fix-1: a board held back while the focus is on the foot bar's button (he went there to press it) is not drawn yet: drawn, the
    // button would go from under him, and the focus to the page. Only a board.
    var on = doc.activeElement;
    if (on && on.matches && on.matches("button[data-qa-show-newer]") && doc.querySelectorAll("[data-qa-board][data-qa-newer]").length) return;
    var anchor = anchorOf(doc);
    ctx.moved = null;
    list(doc.querySelectorAll("[data-qa-unit]")).forEach(function (one) {
      var key = keyOf(one);
      if (ctx.flown[key] && !sendingIn(one)) {
        // A board's newer copy that a card's press has crossed is older than what that press did (the card says it now): it is
        // never drawn, held back or not, and the next ask draws the board afresh.
        delete ctx.flown[key];
        delete ctx.newer[key];
        removeMark(one);
        ctx.stale = true;
        return;
      }
      if (holdsHim(one, doc)) {
        // A newer state kept while a press of it was on its way, and he is still in it (the request failed, his text in the box): held back.
        if (ctx.newer[key] && !one.hasAttribute("data-qa-newer") && !one.hasAttribute("data-qa-gone") && !sendingIn(one)) mark(one);
        return;
      }
      if (one.hasAttribute("data-qa-gone")) {
        if (one.hasAttribute("data-qa-saved")) ctx.lines.say(NOTE_IS_KEPT.replace("%s", tabLabel(doc, "planning") || "Planning"));
        handOn(one, doc, tabOnView(doc));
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
      if (ctx.elsewhere[key]) { delete ctx.elsewhere[key]; ctx.stale = true; }
      drawUnit(one, fresh, doc, ctx, keepBlock);
      if (keepBlock) ctx.stale = true;            // the newer copy is older than that block: the next ask draws afresh
    });
    keepPlace(anchor, doc, ctx, win);          // the page does not jump when a unit is drawn here either (W-H7 fix 4)
    panelsOf(doc).forEach(function (panel) {
      if (panel.hasAttribute("id") || unitsIn(panel).length) return;     // a kept panel has lost its id: it is one of these
      var id = panel.getAttribute("data-qa-panel");
      var was = currentTab(doc) === id;
      var had = false;                                       // the focus was handed to this tab's link, which goes too
      linksOf(doc).forEach(function (link) {
        if (link.getAttribute("data-qa-tab") !== id || !link.closest("li")) return;
        had = had || link === doc.activeElement;
        link.closest("li").remove();
      });
      panel.remove();
      var first = linksOf(doc)[0];
      if (was && first && showTab(doc, first.getAttribute("data-qa-tab")) && win.history && win.history.replaceState) {
        win.history.replaceState(null, "", withTags(doc, first.getAttribute("href")));
      }
      if (had && first) first.focus();
    });
    ctx.lines.count();
    if (ctx.pending && ctx.watch) { ctx.pending = false; ctx.watch(); }
  }

  // He asked for the newer state of a unit he is in: drawn at once. What he typed goes back in the box of the same name, with the focus;
  // with no such box it is shown, to copy.
  function showNewer(doc, ctx, key) {
    var unit = list(doc.querySelectorAll("[data-qa-unit]")).filter(function (one) { return keyOf(one) === key; })[0];
    var fresh = ctx.newer[key];
    if (!unit || !fresh || sendingIn(unit)) return;
    var typed = list(unit.querySelectorAll("textarea")).filter(function (one) { return one.value !== one.defaultValue; })
      .map(function (one) { return { el: one, id: one.getAttribute("id"), value: one.value }; });
    delete ctx.newer[key];
    delete ctx.markedActs[key];
    removeMark(unit);
    if (ctx.elsewhere[key]) { delete ctx.elsewhere[key]; ctx.stale = true; }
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
    var target = focus || (now.hasAttribute("data-qa-board") ? boardSpot(now, ctx.lastCard) : actsOf(now));     // W-J5 fix-1: a board
    if (target && target.focus) target.focus({ preventScroll: true });
    ctx.lines.count();
    if (ctx.pending && ctx.watch) { ctx.pending = false; ctx.watch(); }
  }

  // The section of a ticket that left, after its note was kept as a draft (the service's answer marks the sentence
  // data-qa-draft-saved): the sentence is put in that section, where he was, with the focus; its box goes (its text is the draft now);
  // a button shows the tab that holds the draft. False, and nothing done, for anything else (a refusal keeps the box and the text).
  function savedElsewhere(doc, ctx, form, fresh) {
    var said = fresh.querySelector ? fresh.querySelector("[data-qa-draft-saved]") : null;
    var unit = form.closest ? form.closest("[data-qa-unit]") : null;
    // W-J12: a team round's section that left, answered by the service (nothing sent, his note kept, where it is shown): that answer
    // is the one sentence, so the page's own "it has moved" line goes. The section stays marked as gone, and leaves when he does.
    if (unit && unit.hasAttribute("data-qa-gone") && unit.hasAttribute("data-qa-team")) {
      list(unit.children).forEach(function (one) { if (one.hasAttribute("data-qa-gone-note")) one.remove(); });
    }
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
    ctx.lines.count();
    return true;
  }

  // The page's two status lines (W-H7 fix 1), in a bar fixed to the foot of the window. Each is true at every moment it is shown.
  // - The live line ([data-qa-said], polite) says an event once: what a draw changed, and a state beginning or ending (the board or this
  //   service not answering, and answering again; signed out). It is cleared, silently, config.said_ms after it
  //   was said, and at once when a section it says is held back is released. What stops the page stays: it stays true.
  // - The held line ([data-qa-held], not live) says what is held back now, counted from the page each time a unit is drawn, marked or
  //   released, and is empty when nothing is. Correcting it is never announced. While the live line is saying the same thing the held
  //   line leaves it to it, so the bar says it once. With something held back the bar ends with the one button that draws it all.
  // The bar's real height is given to the page's rules (--qa-bar on the root: the scroll padding and the chat's button follow it;
  // --qa-bar-room, the tallest it has been, is the room kept under the content, which never shrinks, so nothing moves when the bar goes),
  // and what has the focus is not left under a bar that grew.
  function makeLines(win, doc, config) {
    var region = doc.querySelector("[data-qa-said]");
    var heldEl = doc.querySelector("[data-qa-held]");
    var bar = doc.querySelector("[data-qa-lines]");
    var lines = { timer: null, heldAt: 0, height: 0, room: 0, button: null };
    // What has the focus is not left under the bar: the page is scrolled until its foot is clear (never so far that its top leaves the
    // window). Asked when the bar grew, and when the focus moves: a browser brings a text box's caret into view, not the box.
    var uncover = function () {
      var active = doc.activeElement;
      if (!lines.height || !active || active === doc.body || !active.closest || active.closest("[data-qa-lines], [data-qa-chat]")) return;
      var at = active.getBoundingClientRect();
      var under = at.bottom - bar.getBoundingClientRect().top;
      if (under > 0 && win.scrollBy) win.scrollBy(0, Math.min(under + BAR_GAP_PX, Math.max(at.top, 0)));
    };
    var fit = function () {
      var root = doc.documentElement;
      if (!bar || !root || !root.style) return;
      var height = Math.ceil(bar.getBoundingClientRect().height);
      var grew = height > lines.height;
      lines.height = height;
      root.style.setProperty("--qa-bar", height + "px");
      if (height > lines.room) { lines.room = height; root.style.setProperty("--qa-bar-room", height + "px"); }
      if (grew) uncover();
    };
    var show = function () {
      var n = heldUnits(doc).length;
      var words = n === 0 || lines.heldAt ? "" : heldWords(n) + ".";
      if (heldEl && heldEl.textContent !== words) heldEl.textContent = words;
      if (bar && n && !lines.button) {
        lines.button = doc.createElement("button");
        lines.button.setAttribute("type", "button");
        lines.button.className = "qa-btn";
        lines.button.setAttribute("data-qa-show-newer", "");
        lines.button.textContent = SHOW_NEWER;
        bar.appendChild(lines.button);
      }
      if (!n && lines.button) { lines.button.remove(); lines.button = null; }
      fit();
    };
    lines.clear = function () {
      if (lines.timer) win.clearTimeout(lines.timer);
      lines.timer = null;
      lines.heldAt = 0;
      if (region && region.textContent !== "") region.textContent = "";
      show();
    };
    // `options.held`: the words say what is held back; `options.keep`: they stay; `options.signIn`: a sign-in link follows.
    lines.say = function (words, options) {
      if (!region || !words) return;
      options = options || {};
      if (lines.timer) win.clearTimeout(lines.timer);
      lines.timer = null;
      region.textContent = words;
      if (options.signIn) region.appendChild(signInLink(doc));
      lines.heldAt = options.held ? heldUnits(doc).length : 0;
      if (!options.keep) lines.timer = win.setTimeout(lines.clear, config.said_ms);
      show();
    };
    // The live line is cleared when it still says these words (W-J9: a press on its way, once it has answered).
    lines.unsay = function (words) { if (region && region.textContent === words) lines.clear(); };
    lines.count = function () {
      if (lines.heldAt && heldUnits(doc).length < lines.heldAt) lines.clear();     // a section it said was held back is not any more
      else show();
    };
    if (win.addEventListener) win.addEventListener("resize", fit);
    doc.addEventListener("focusin", uncover);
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
    if (result.held) parts.push(heldWords(result.held, parts.length > 0));
    var words = parts.length > 1 ? parts.slice(0, -1).join(", ") + " and " + parts[parts.length - 1] + "." : parts.length ? parts[0] + "." : "";
    return result.landed ? (words ? words + " " : "") + result.landed : words;
  }

  // The foot bar's button: every unit held back is drawn at once. The one he is in, or was in last, is drawn last, so the focus ends there.
  function showAllNewer(doc, ctx) {
    var active = doc.activeElement;
    var inNow = active && active.closest ? active.closest("[data-qa-unit]") : null;
    var mine = inNow ? keyOf(inNow) : ctx.last;
    var keys = heldUnits(doc).map(keyOf);
    keys.filter(function (key) { return key !== mine; }).concat(keys.filter(function (key) { return key === mine; }))
      .forEach(function (key) { showNewer(doc, ctx, key); });
  }

  // Starts the asking, when the page carries #qa-refresh (the view does). `watch` starts the held and pending watch again, for a
  // block drawn with data-qa-pending. Returns { stop, release }, or null on a page that is not the view.
  function startRefresh(win, doc, watch, archive, held) {
    var el = doc.querySelectorAll("#qa-refresh")[0];
    if (!el) return null;
    var config = JSON.parse(el.getAttribute("data-qa-refresh"));
    var frame = framed(win);
    var phase = phaseQuery(doc);
    var lines = makeLines(win, doc, config);
    var ctx = { newer: {}, markedActs: {}, page: {}, watch: watch, pending: false, stale: false, lines: lines, held: held, settling: {}, moved: null, last: null, elsewhere: {}, flown: {} };
    var state = { version: el.getAttribute("data-qa-version"), ages: el.getAttribute("data-qa-ages"), delay: config.poll_ms, timer: null,
                  stopped: false, out: false, asking: false, serviceOk: true, boardOk: true, notes: [], notesHeld: false };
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
      held.stopped();
    };
    // Signed out, learned by whichever of the page's asks heard it first (this poll, a held or pending watch, the Archive): said once,
    // and everything of the page stops asking at once: the poll, the watches (held.halt) and the Archive's retries.
    // Everything of the page stops asking: the poll, the watches (held.halt) and the Archive's retries. The one way the page halts.
    var haltAll = function () {
      stop();
      held.halt();
      if (archive) archive.stop();
    };
    var signedOut = function () {
      if (state.out) return;
      state.out = true;
      haltAll();
      cover(READ_STOPPED);
      lines.say(SIGNED_OUT, { keep: true, signIn: true });
    };
    var failed = function () {
      state.delay = nextDelay(state.delay, config, false);
      cover(NO_SERVICE.replace("%s", String(Math.round(state.delay / 1000))));
      if (state.serviceOk) { state.serviceOk = false; state.notes.push(SERVICE_LOST); }
    };
    var refused = function (response) {
      if (response.status === 401) { signedOut(); return true; }
      if (!response.ok) { failed(); return true; }
      return false;
    };
    var get = function (url) { return win.fetch(url, { method: "GET", credentials: "same-origin" }); };
    var drawing = 0;              // W-J23: which draw was asked last: an answer to an earlier one (another filter) is not drawn over it
    var draw = function () {
      var tab = currentTab(doc);
      var sub = archive && archive.open() ? "&sub=archive" : "";            // W-H11: the tab row's links keep the Archive
      var mine = drawing += 1;
      return get("/view/board?tab=" + encodeURIComponent(tab) + sub + (frame ? "&frame=1" : "") + phase + tagsQuery(doc)).then(function (response) {
        if (mine !== drawing) return undefined;
        if (refused(response)) return undefined;
        return response.text().then(function (html) {
          if (mine !== drawing) return undefined;
          var fragment = new win.DOMParser().parseFromString(html, "text/html").body.querySelector("[data-qa-fragment]");
          if (!fragment) return failed();
          if (doc.visibilityState === "hidden") return undefined;        // a draw may ask (a held press that settled): not while hidden
          if (!fragment.hasAttribute("data-qa-lanes")) { haltAll(); cover(READ_STOPPED); lines.say(OLDER_SERVICE, { keep: true }); return undefined; }
          // Where the lanes are shown, what the cards did is said once (W-J5); in the stacked list (narrow, the bubble's window), what
          // its sections did, as before: a team ticket's card he cannot see there is not said to have arrived.
          var before = held.lanesShown() ? cardLanes(doc) : null;
          var result = drawBoard(doc, fragment, ctx, win);
          if (before) laneCounts(result, before, cardLanes(doc));
          ctx.stale = false;
          state.version = fragment.getAttribute("data-qa-version");
          state.ages = fragment.getAttribute("data-qa-ages");
          el.setAttribute("data-qa-version", state.version);
          el.setAttribute("data-qa-ages", state.ages);
          // W-J23: the lanes' filter as it now holds (a tag that left the lane is out of it, so out of the next address and ask); none
          // drawn (the switch turned off): the page writes its addresses as before.
          if (fragment.hasAttribute("data-qa-tags")) el.setAttribute("data-qa-tags", fragment.getAttribute("data-qa-tags"));
          else el.removeAttribute("data-qa-tags");
          lines.count();
          if (result.held) result.held = heldUnits(doc).length;     // said as the bar says it: what is held back now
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
      var query = [frame ? "frame=1" : "", extra, phase.slice(1), tagsQuery(doc).slice(1)].filter(Boolean).join("&");
      get("/view/version" + (query ? "?" + query : "")).then(function (response) {
        if (refused(response)) return undefined;
        return response.json().then(function (found) {
          if (doc.visibilityState === "hidden") return undefined;        // hidden while the ask was out: nothing more is asked; back in front it asks afresh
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
    var later = function (event) {
      var left = event && event.type === "focusout" && event.target && event.target.closest ? event.target.closest("[data-qa-unit]") : null;
      if (left) ctx.last = keyOf(left);                      // the unit he was in last: where the foot bar's button puts the focus
      // A control the page rested the focus on is his once the focus has left it: back on it, he is on it (holdsHim).
      if (left && event.target.matches && event.target.matches("a[data-qa-rest], button[data-qa-rest]")) event.target.removeAttribute("data-qa-rest");
      if (left) { var onCard = cardHolding(event.target); ctx.lastCard = onCard ? onCard.getAttribute("data-qa-card") : null; }
      win.setTimeout(function () { release(doc, ctx, win); }, 0);
    };
    doc.addEventListener("focusout", later);
    doc.addEventListener("toggle", later, true);          // an opener closing; toggle does not bubble, so it is heard on the way down
    doc.addEventListener("click", function (event) {
      var orphans = event.target && event.target.closest ? event.target.closest("button[data-qa-show-orphans]") : null;
      if (orphans) {
        event.preventDefault();
        var link = linksOf(doc).filter(function (one) { return one.getAttribute("data-qa-tab") === "planning"; })[0];
        if (showTab(doc, "planning") && link && win.history && win.history.replaceState) win.history.replaceState(null, "", withTags(doc, link.getAttribute("href")));
        var block = doc.getElementById("acts-orphans");
        if (block) block.focus({ preventScroll: false });
        return;
      }
      var button = event.target && event.target.closest ? event.target.closest("button[data-qa-show-newer]") : null;
      if (!button) return;
      event.preventDefault();
      showAllNewer(doc, ctx);
    });
    // W-J23: a lane's tag button. Its form is the page's address with the choice it would make (it works without script); here the
    // address is changed in place (an open card's panel, and what is typed anywhere, stay) and the board part is drawn again with the
    // choice, the focus back on the same button in its board drawn again (resting on it, as on a card's answer: the board is drawn under it).
    doc.addEventListener("click", function (event) {
      var pressed = event.target && event.target.closest ? event.target.closest("button[data-qa-lane-tag]") : null;
      if (!pressed || event.defaultPrevented || state.stopped || tagsDrawn(doc) === null || !win.history || !win.history.replaceState) return;
      event.preventDefault();
      // The choice with this button switched, from the choice the page holds now (the one the last click asked a draw for, or the
      // last draw's), never the button's own value: that was written for the board as drawn, and a click made before an earlier
      // click's board is drawn would undo that click.
      var which = pressed.getAttribute("data-qa-lane-tag");
      el.setAttribute("data-qa-tags", tagSwitched(tagsDrawn(doc), which));
      var where = win.location;
      win.history.replaceState(null, "", withTags(doc, (where.pathname || "/") + (where.search || "") + (where.hash || "")));
      var board = pressed.closest("[data-qa-board]");
      if (doc.activeElement !== pressed) pressed.focus({ preventScroll: true });     // not every browser focuses a clicked button
      pressed.setAttribute("data-qa-rest", "");
      draw().then(function () {
        var again = board && doc.contains(board) ? byAttr(board, "button[data-qa-lane-tag]", "data-qa-lane-tag", which) : null;
        pressed.removeAttribute("data-qa-rest");
        if (!again || again === pressed) return;
        again.focus({ preventScroll: true });      // his own control again: a later change of the board is held back under it
      }).catch(failed);
    });
    doc.addEventListener("visibilitychange", function () {
      if (state.stopped) return;
      cancel();
      if (doc.visibilityState === "hidden") { cover(STOPPED_HIDDEN); return; }
      heard(ASKING_AGAIN);
      ask();                                                 // back in front: ask at once
    });
    schedule();
    return { stop: stop, signedOut: signedOut, release: function () { release(doc, ctx, win); }, asking: function () { return !state.stopped; },
             heldOver: function () { ctx.stale = true; },       // the held watch ran out: the next ask draws afresh, so a settle it missed is seen
             say: function (words) { lines.say(words); }, unsay: lines.unsay,
             // W-J9: a unit held back whose press is now on its way is no longer said to be: release draws or marks it after the answer.
             sending: function (form) {
               var one = form.closest ? form.closest("[data-qa-unit]") : null;
               if (one && one.hasAttribute("data-qa-newer")) { removeMark(one); lines.count(); }
               // W-J5: so is a board held back whose card presses (the card's button, or the panel's with the card behind it).
               list(doc.querySelectorAll("[data-qa-board][data-qa-unit]")).forEach(function (board) {
                 if (!ctx.newer[keyOf(board)] || !sendingIn(board)) return;
                 ctx.flown[keyOf(board)] = true;
                 removeMark(board);
                 lines.count();
               });
             },
             elsewhere: function (form, fresh) { return savedElsewhere(doc, ctx, form, fresh); } };
  }

  // --- W-H11: the Archive (a page without [data-qa-archives] runs none of this) ---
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
    var frame = (framed(win) ? "&frame=1" : "") + phaseQuery(doc);      // W-J6: the Archive's own links keep the board's filter
    // A hidden tab asks nothing: a retry that falls due then is kept, and made when the page is in front again.
    var away = function () { return doc.visibilityState === "hidden"; };
    var kept = [];
    var later = deps.later || function (fn, ms) { return win.setTimeout(function () { if (ended) return; if (away()) kept.push(fn); else fn(); }, ms); };
    doc.addEventListener("visibilitychange", function () { if (!away() && !ended) kept.splice(0).forEach(function (fn) { fn(); }); });
    var Observer = deps.IntersectionObserver || win.IntersectionObserver;
    var loading = new WeakSet(), asking = new WeakSet();
    // An answer that says he is signed out (deps.signedOut) ends the retries: nothing more is asked by itself.
    var ended = false;
    var fetchPage = function (url) {
      return win.fetch(url, { method: "GET", credentials: "same-origin" }).then(function (response) {
        if (deps.signedOut && deps.signedOut(response)) ended = true;
        return response;
      });
    };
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
      if (!section || !link || !listed || section.hasAttribute("hidden") || !open() || loading.has(section) || away()) return undefined;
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

    // Where the focus goes from an Archive item that went with no other beside it: the Archive's own sub-tab link.
    function onView() {
      return list(doc.querySelectorAll("a[data-qa-sub]")).filter(function (one) { return one.getAttribute("aria-current") === "page"; })[0] || tabOnView(doc);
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
        if (!holdsHim(one, doc)) { handOn(one, doc, onView()); one.remove(); return; }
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
        if (changed && holdsHim(old, doc)) kept = true;
        else if (changed) {
          var drawn = doc.importNode(one, true);
          var at = summaryAt(old, doc);                       // focus resting on a closed opener's summary goes to the same one drawn
          var rested = at < 0 && old.contains(doc.activeElement);
          old.replaceWith(drawn);
          var again = at >= 0 ? list(drawn.querySelectorAll("summary"))[at] : rested ? drawn.querySelector("h3 a") : null;
          if (again) again.focus({ preventScroll: true });
          old = drawn;
        }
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
        win.history.replaceState(null, "", withTags(doc, sub.getAttribute("href")));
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
      open: open, answered: answered, more: more, show: show, stop: function () { ended = true; },
      pollQuery: function () { return open() ? "tab=" + encodeURIComponent(currentTab(doc)) + "&sub=archive" : ""; }
    };
  }

  // --- W-J5: the six-lane board (the only full page since W-J16) ---
  // Wide (the width the service names on the page's main element, data-qa-wide: the media query its stylesheet uses) and outside the
  // bubble's window (the frame's body class, the stylesheet's own hook: the window is the stacked list at any width), the lanes are shown and today's
  // sections are not, but the open card's, laid out as a panel on the right (CSS). One set of sections: nothing is drawn twice, so a
  // window widened or narrowed loses no typed text and no open card. A card's identifier and its Open button are links to the page with
  // the card open (card=<identifier>): without script they are followed and the service draws it open; with script the section is shown
  // in place. Esc and the Close link close it, the focus back on the card. A card's Start or Accept is the section's own form's button
  // (form=...): the same post; with text typed in the section's box the card opens instead, so nothing typed goes unseen.

  function byAttr(doc, selector, name, value) {
    return list(doc.querySelectorAll(selector)).filter(function (one) { return one.getAttribute(name) === value; })[0] || null;
  }
  // The one place each of these is asked. The page names the wide layout's media query on its main element; a ticket's card and its
  // section carry the same key.
  function lanesRoot(doc) { return doc.querySelectorAll("main[data-qa-wide]")[0] || null; }
  function cardOf(within, key) { return key ? byAttr(within, "li[data-qa-card]", "data-qa-card", key) : null; }
  // W-J23: the card where the focus can go: one the lane's filter does not show is in the page, hidden, and takes no focus (the focus
  // sent to it would be dropped to the page), so it is as a card whose ticket left.
  function shownCard(within, key) {
    var card = cardOf(within, key);
    return card && !card.hasAttribute("hidden") ? card : null;
  }
  function sectionOf(doc, key) { return key ? byAttr(doc, "article[data-qa-card-of]", "data-qa-card-of", key) : null; }
  function cardHolding(el) { return el && el.closest ? el.closest("li[data-qa-card]") : null; }

  // W-J24: a lane's policy is the tooltip on its name (_lane_policy.html). The stylesheet shows it on hover and on keyboard focus; here a
  // tap or a click opens and closes it (a touch screen has no hover, and a tapped button is not focused in every browser), one open at
  // a time, a click elsewhere closing it; Esc hides it where he is, the focus left where it is, until he leaves the name (focus or
  // pointer), and closes one he opened. Esc that hid one is taken, so an open card's panel stays: the next Esc closes that.
  // Open by a tap is marked on the name (data-qa-tip-open), for the stylesheet: the tooltip is the name's description, not a disclosure, so
  // the name carries no aria-expanded (a screen reader would say "collapsed" of every lane's name).
  var LANE_NAME = "button[data-qa-lane-name]", TIP_OPEN = "data-qa-tip-open", TIP_HUSHED = "data-qa-hushed";
  function laneTips(doc) {
    var names = function () { return list(doc.querySelectorAll(LANE_NAME)); };
    var is = function (one, state, otherwise) { try { return one.matches(state); } catch (e) { return otherwise; } };
    var tipOf = function (one) { return doc.getElementById(one.getAttribute("aria-describedby") || ""); };
    // He is on a name: the pointer on it or on its tooltip (reached across the gap), or the keyboard's focus on it. A name a click
    // focused, with no focus ring, is not the keyboard's: its tooltip is the pointer's, shown and hidden by where the pointer is.
    var pointed = function (one) { var tip = tipOf(one); return is(one, ":hover", false) || Boolean(tip && is(tip, ":hover", false)); };
    var keyed = function (one) { return is(one, ":focus-visible", doc.activeElement === one); };
    doc.addEventListener("click", function (event) {
      var target = event.target && event.target.closest ? event.target : null;
      if (target && target.closest(".qa-lane-policy")) return;                 // in the open tooltip: it stays
      var name = target ? target.closest(LANE_NAME) : null;
      names().forEach(function (one) {
        var opened = one === name && !one.hasAttribute(TIP_OPEN);
        if (opened) one.setAttribute(TIP_OPEN, ""); else one.removeAttribute(TIP_OPEN);
        // The second tap closes it where it can be seen: a tapped name keeps its hover on a touch screen (a clicked one has the
        // pointer on it), which would still show it, so it is hidden as Esc hides it, until he leaves the name or taps it again. A
        // tap elsewhere is his leaving it too (a touch screen tells of no pointer leaving), unless the keyboard's focus is on it.
        if (one === name && !opened) one.setAttribute(TIP_HUSHED, "");
        else if (opened || !keyed(one)) one.removeAttribute(TIP_HUSHED);
      });
    });
    doc.addEventListener("keydown", function (event) {
      if (event.key !== "Escape") return;
      var hid = false;
      names().forEach(function (one) {
        // Hidden where he is (it would show again at once), until he leaves; one he opened and left is only closed, so his next
        // visit shows it.
        var his = pointed(one) || keyed(one);
        if (!one.hasAttribute(TIP_HUSHED) && (his || one.hasAttribute(TIP_OPEN))) hid = true;
        if (his) one.setAttribute(TIP_HUSHED, "");
        one.removeAttribute(TIP_OPEN);
      });
      if (hid) event.preventDefault();
    });
    var leave = function (event) {
      var from = event.target && event.target.closest ? event.target : null;
      var tip = from ? from.closest(".qa-lane-policy") : null;
      var name = !from ? null : tip ? byAttr(doc, LANE_NAME, "aria-describedby", tip.getAttribute("id")) : from.closest(LANE_NAME);
      var to = event.relatedTarget;
      if (!name || (to && (name.contains(to) || (tip || tipOf(name) || name).contains(to)))) return;
      if (event.type === "mouseout" && keyed(name)) return;                     // still his by the keyboard: hidden until he leaves it
      name.removeAttribute(TIP_HUSHED);
    };
    doc.addEventListener("focusout", leave);
    doc.addEventListener("mouseout", leave);
    // The pointer entering a hidden name afresh shows it again, whatever has the focus (a clicked name keeps the focus, and Esc gives
    // it the focus ring, so it would stay hidden until the focus moved). Not a touch: a tap's own hover must not undo the tap's close.
    doc.addEventListener("pointerover", function (event) {
      var name = event.target && event.target.closest ? event.target.closest(LANE_NAME) : null;
      var from = event.relatedTarget;
      if (name && event.pointerType !== "touch" && !(from && name.contains(from))) name.removeAttribute(TIP_HUSHED);
    });
  }

  // A board drawn again (the poll, a filter's click) draws its names afresh: a tooltip he opened stays open, one he hid stays hidden.
  function tipsOf(board) {
    var marked = function (attr) {
      return list(board.querySelectorAll(LANE_NAME)).filter(function (one) { return one.hasAttribute(attr); })
        .map(function (one) { return one.getAttribute("data-qa-lane-name"); });
    };
    return { open: marked(TIP_OPEN), hushed: marked(TIP_HUSHED) };
  }
  function tipsBack(board, tips) {
    var mark = function (attr) { return function (lane) { var one = byAttr(board, LANE_NAME, "data-qa-lane-name", lane); if (one) one.setAttribute(attr, ""); }; };
    tips.open.forEach(mark(TIP_OPEN));
    tips.hushed.forEach(mark(TIP_HUSHED));
  }
  // Where the focus goes from a card that is no longer shown (narrowed): its ticket's title, else the tab.
  // W-J12: a team round's section shows no title in the stack: an Open to answer one's line, else the tab.
  function fromCard(doc, card) {
    var article = sectionOf(doc, card.getAttribute("data-qa-card"));
    var team = article && article.hasAttribute("data-qa-team");
    return (article ? article.querySelector(team ? ".qa-team-line a" : "h3 a") : null) || tabOnView(doc);
  }

  // The card's part (its press or opener) drawn again from a block of notes and buttons placed on the page: the block carries it in a
  // template the service drew. `submitter`: a card's button that pressed: the focus goes to what the card now says.
  // Fix-1: a part with nothing new is left as it is (the held watch draws its block every few seconds), and a part he is on (the focus
  // on its button or link, not resting on a sentence) is never drawn under him: it is kept for when he leaves it (cardsAfter).
  var cardsLeft = typeof WeakMap === "function" ? new WeakMap() : null;
  function leftFor(doc) {
    if (!cardsLeft) return {};
    if (!cardsLeft.has(doc)) cardsLeft.set(doc, {});
    return cardsLeft.get(doc);
  }
  // W-J16 (b): a Start ticket's block carries its card's "starts by itself" line too: drawn on the card's waits-for box, if it has one.
  function cardStarts(doc, acts) {
    var template = acts.querySelector("template[data-qa-card-starts-of]");
    var source = template ? (template.content || template).firstElementChild : null;
    var old = source ? byAttr(doc, "[data-qa-card-starts]", "data-qa-card-starts", template.getAttribute("data-qa-card-starts-of")) : null;
    if (old && !acts.contains(old) && old.textContent !== source.textContent) old.textContent = source.textContent;
  }

  function cardActs(doc, acts, submitter) {
    var template = acts && acts.querySelector ? acts.querySelector("template[data-qa-card-act-of]") : null;
    if (!template) return;
    cardStarts(doc, acts);
    var key = template.getAttribute("data-qa-card-act-of");
    var source = (template.content || template).firstElementChild;
    var old = byAttr(doc, "[data-qa-card-act]", "data-qa-card-act", key);
    if (!source || !old) return;
    var pressedHere = Boolean(cardHolding(submitter));     // before its part is replaced
    var drawn = doc.importNode(source, true);
    // What the press came back with is said once, as a block's sentence is (keepSentences): drawn again, the card keeps it, and the
    // focus resting in the card's part stays in it.
    // (W-J16: not a failed press's note: the part is drawn again because what the board has moved, and it says what stands now.)
    var kept = old.querySelector(".qa-card-said:not([data-qa-failed])");
    if (kept && !drawn.querySelector(".qa-card-said")) drawn.insertBefore(doc.importNode(kept, true), drawn.firstChild);
    var waiting = leftFor(doc);
    delete waiting[key];
    if (!pressedHere && drawn.outerHTML === old.outerHTML) return;
    var active = doc.activeElement;
    var resting = old.contains(active);
    if (resting && !pressedHere && active.getAttribute("tabindex") !== "-1") { waiting[key] = acts; return; }
    old.replaceWith(drawn);
    // A held press that settled: the chip its card carried for it goes with the part (the board itself may be held under his focus).
    if (old.querySelector(".qa-card-held") && !drawn.querySelector(".qa-card-held")) {
      list((cardHolding(drawn) || drawn).querySelectorAll("[data-qa-chip-settling]")).forEach(function (one) { one.remove(); });
    }
    if (pressedHere || resting) {
      // On what the card now says, else on its control (a held press given back: the button is there again), never to the page.
      var said = drawn.querySelector("[tabindex]") || drawn.querySelector("a, button");
      if (said && said.matches("[tabindex]")) said.setAttribute("data-qa-rest", "");      // W-J13: resting, as a section's heading is
      if (said) said.focus({ preventScroll: true });
    }
  }

  // The card parts kept while he was on them, drawn now from their blocks (still on the page) unless he is on one still.
  function cardsAfter(doc) {
    var waiting = leftFor(doc);
    Object.keys(waiting).forEach(function (key) {
      var acts = waiting[key];
      delete waiting[key];
      if (acts.isConnected) cardActs(doc, acts, null);
    });
  }

  // Where the focus goes on a board drawn again when it was on a card: the same card's first link or button, else the board's head
  // (its count), never the page.
  function boardSpot(board, key) {
    var card = board ? shownCard(board, key) : null;
    var control = card ? card.querySelector("a, button") : null;
    if (control) return control;
    var head = board ? board.querySelector(".qa-board-count") : null;
    if (head) head.setAttribute("tabindex", "-1");
    return head;
  }

  // W-J13: the focus the page put on a card's answer (data-qa-rest) rests, as on a section's heading: a board drawn again under it
  // puts it back on that ticket's card in its new place, the card keeping what the press said (as cardActs keeps it), else on the
  // card's first control (resting too, until he leaves it), or on the board's head if the ticket left. What a resting focus in this
  // board is on: the card and its words (no card: the head it was put back on, which it stays on).
  function restingOnCard(active, board) {
    if (!(active && active.matches && active.matches("[data-qa-rest], " + LANE_NAME) && board.contains(active))) return null;
    var card = cardHolding(active);
    var part = card ? active.closest("[data-qa-card-act]") : null;
    return { key: card ? card.getAttribute("data-qa-card") : null, from: active, said: part ? part.querySelector(".qa-card-said") : null,
             lane: active.getAttribute("data-qa-lane-name") };
  }

  function restOnCard(board, rest, doc, ctx) {
    var name = rest.lane ? byAttr(board, LANE_NAME, "data-qa-lane-name", rest.lane) : null;      // W-J24: the same lane's name
    if (name) { name.focus({ preventScroll: true }); ctx.moved = { from: rest.from, to: name }; return; }
    var card = shownCard(board, rest.key);
    var part = card ? card.querySelector("[data-qa-card-act]") : null;
    if (part && rest.said && !part.querySelector(".qa-card-said")) part.insertBefore(doc.importNode(rest.said, true), part.firstChild);
    var sentence = part ? part.querySelector("[tabindex]") : null;
    var target = sentence || boardSpot(board, rest.key);
    if (!target) return;
    target.setAttribute("data-qa-rest", "");              // on a card with no part of its own, its link: his again once he leaves it
    target.focus({ preventScroll: true });
    ctx.moved = { from: rest.from, to: target };          // the page keeps its place (keepPlace)
  }

  // Each card's lane and the mark of its own content on the page (key -> "lane mark"), or null with no board: what a draw of the board
  // did, said once. A card that moved, changed what it says, or both, is one changed ticket.
  function cardLanes(doc) {
    var boards = list(doc.querySelectorAll("[data-qa-board]"));
    if (!boards.length) return null;
    var found = {};
    boards.forEach(function (board) {
      list(board.querySelectorAll("section.qa-lane")).forEach(function (lane, at) {
        list(lane.querySelectorAll("li[data-qa-card]")).forEach(function (card) { found[card.getAttribute("data-qa-card")] = at + " " + card.getAttribute("data-qa-card-mark"); });
      });
    });
    return found;
  }

  function laneCounts(result, before, after) {
    result.arrived = Object.keys(after).filter(function (key) { return !(key in before); }).length;
    result.left = Object.keys(before).filter(function (key) { return !(key in after); }).length;
    result.changed = Object.keys(after).filter(function (key) { return key in before && before[key] !== after[key]; }).length;
  }

  function startCards(win, doc) {
    // The page names the wide layout's media query on its main element, the board drawn or not.
    var root = lanesRoot(doc);
    if (!root) return null;
    var query = root.getAttribute("data-qa-wide");
    var media = win.matchMedia && query ? win.matchMedia(query) : null;
    // The bubble's window is never wide: it is the stacked list at any width, by the frame's body class (as the stylesheet keys on it).
    var framedBody = String(doc.body.className).split(/\s+/).indexOf("qa-framed") !== -1;
    var wide = function () { return !framedBody && Boolean(media && media.matches); };
    var cards = { released: null, wide: wide };
    laneTips(doc);                // W-J24: before the panel's Esc, which an Esc that hid a tooltip leaves alone
    var openOne = function () { return doc.querySelectorAll("article[data-qa-open-card]")[0] || null; };
    var cardLink = function (key) {
      var card = shownCard(doc, key);
      return card ? card.querySelector("a[data-qa-card-open]") || card.querySelector("a") : null;
    };
    // The address of an open card (fix-1, b): whenever a panel is open, the address names it, so a reload lands on it. Opening and
    // closing replace the address (history.replaceState), as the tabs do: Back leaves the page, as it did before the panel opened.
    var hrefOf = function (key) {
      var card = cardOf(doc, key);
      var link = card ? card.querySelector("a[data-qa-card-open]") : null;
      return link ? link.getAttribute("href") : null;
    };
    var open = function (key, href, stay) {
      var article = sectionOf(doc, key);
      if (!article) return false;
      var was = openOne();
      if (was && was !== article) was.removeAttribute("data-qa-open-card");
      article.setAttribute("data-qa-open-card", "");
      var address = href || hrefOf(key);
      if (address && win.history && win.history.replaceState) win.history.replaceState(null, "", withTags(doc, address));
      var close = article.querySelector("[data-qa-card-close]");
      if (close && wide() && !stay) close.focus();             // `stay`: opened for where he already is (a widened window)
      if (was && was !== article && cards.released) cards.released();
      if (wide() && article.getAttribute("data-qa-team") === "answer") asked(article, key);
      return true;
    };
    // W-J12: an Open to answer panel opened asks the service for what he is asked (the last comment an agent wrote): the service reads that
    // one ticket's comments, at most once in the one-ticket floor, and the answer is drawn in the panel. Nothing else of the panel changes,
    // and nothing is said when it fails: the panel keeps what it showed, its notes box with it.
    var asked = function (article, key) {
      if (!win.fetch) return;
      win.fetch("/view/asked?key=" + encodeURIComponent(key), { method: "GET", credentials: "same-origin" }).then(function (response) {
        return response.ok ? response.text() : null;
      }).then(function (html) {
        var fresh = html ? new win.DOMParser().parseFromString(html, "text/html").body.querySelector("[data-qa-asked]") : null;
        var old = article.isConnected ? article.querySelector("[data-qa-asked]") : null;
        if (fresh && old && fresh.getAttribute("data-qa-asked") === key) old.replaceWith(doc.importNode(fresh, true));
      }).catch(function () { return undefined; });
    };
    // Closed (Esc, Close, a click on the board outside it): the section is hidden again, nothing in it changed (what he typed stays in
    // its box, as before). `back`: the focus goes to the card it was opened from, else (its ticket has left) to the board's head.
    var close = function (back) {
      var article = openOne();
      if (!article) return false;
      article.removeAttribute("data-qa-open-card");
      var button = article.querySelector("[data-qa-card-close]");
      if (button && win.history && win.history.replaceState) win.history.replaceState(null, "", withTags(doc, button.getAttribute("data-qa-card-close")));
      if (back !== false && wide()) {
        var panel = article.closest("[data-qa-panel]");
        var to = cardLink(article.getAttribute("data-qa-card-of")) || boardSpot(panel ? panel.querySelector("[data-qa-board]") : null, "");
        if (to) to.focus();
      }
      if (cards.released) cards.released();               // a section held while it was open is drawn now
      return true;
    };
    // Fix-1 (i), ruled 2026-12-10: a click on the board outside the open panel closes it, as Esc does: the pointer went down and came up
    // on the board, outside the panel (a click that began in the panel, selecting text, does not). On a card's control the control acts
    // too (another card's opener moves the panel; a press presses), so a card the panel covers is reached in two clicks.
    var downAt = null;
    var onBoard = function (el, panel) { return Boolean(el && el.closest && el.closest("[data-qa-board]") && !panel.contains(el)); };
    doc.addEventListener("pointerdown", function (event) { downAt = event.target || null; });
    doc.addEventListener("keydown", function () { downAt = null; });
    doc.addEventListener("click", function (event) {
      var down = downAt;
      downAt = null;
      if (event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      var target = event.target && event.target.closest ? event.target : null;
      if (!target) return;
      var panel = openOne();
      // W-J23: but a lane's filter button: it narrows the lane under the open panel, which stays, as it does from the keyboard. W-J24:
      // nor a lane's name or its tooltip: they open or close the tooltip only.
      if (panel && wide() && onBoard(target, panel) && onBoard(down, panel) && !target.closest("button[data-qa-lane-tag], " + LANE_NAME + ", .qa-lane-policy")) {
        var control = target.closest("a, button, input, select, textarea, summary, label");
        if (!(control && control.matches("a[data-qa-card-open]"))) close(!control);
      }
      var opener = target.closest("a[data-qa-card-open]");
      if (opener && wide() && open(opener.getAttribute("data-qa-card-open"), opener.getAttribute("href"))) { event.preventDefault(); return; }
      var closer = target.closest("[data-qa-card-close]");
      if (closer && openOne() && wide()) { event.preventDefault(); close(); return; }
      var press = target.closest("button[data-qa-card-press]");
      if (press) {
        var form = doc.getElementById(press.getAttribute("form") || "");
        var key = form && form.closest(".qa-acts") ? String(form.closest(".qa-acts").getAttribute("id")).replace(/^acts-/, "") : "";
        // Text typed in the section's box would go with the press: the card opens instead, so it is seen and pressed there.
        if (form && hasTypedText(form) && open(key, null)) { event.preventDefault(); return; }
      }
      var newTicket = target.closest("a[data-qa-goto-new]");
      if (newTicket && showTab(doc, "planning")) {
        event.preventDefault();
        if (win.history && win.history.replaceState) win.history.replaceState(null, "", withTags(doc, newTicket.getAttribute("href")));
        var box = doc.getElementById("note-new");
        if (box) box.focus();
      }
    });
    doc.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !event.defaultPrevented && wide() && openOne()) close();
    });
    // Widened: a section he is in (focus or typed text) becomes the open card, so it stays in view. Narrowed: focus on a card goes to its
    // section's title, or the tab, as the card is no longer shown. Nothing is drawn again either way; what has the focus afterwards is
    // scrolled into view (fix-1, c: a box he was typing in moves with the layout).
    var changed = function () {
      var active = doc.activeElement;
      // W-J21: narrowing hides the open panel before this is told, and a browser then takes the focus from the box in it (Chromium):
      // the element it was taken from stands for where he was.
      var was = (!active || active === doc.body) && blurred && blurred.isConnected ? blurred : null;
      teamWriting(!wide(), was || active);
      if (was && was.closest("article[data-qa-writing]")) was.focus({ preventScroll: true });
      if (wide()) {
        var mine = active && active.closest ? active.closest("article[data-qa-card-of]") : null;
        if (mine && !mine.hasAttribute("data-qa-open-card")) open(mine.getAttribute("data-qa-card-of"), null, true);
      } else {
        var card = cardHolding(active);
        // W-J12: a team round's panel is not shown in the stack (an Open to answer one is its line): the focus leaves its hidden box for
        // the line, else the tab; what he typed stays in the box, and the panel is open again when the window is widened. W-J21: one
        // he is writing in stays shown (teamWriting), and the focus with it.
        var team = !card && active && active.closest ? active.closest("article[data-qa-team]:not([data-qa-writing])") : null;
        var to = card ? fromCard(doc, card) : team ? team.querySelector(".qa-team-line a") || tabOnView(doc) : null;
        if (to) to.focus();
      }
      var now = doc.activeElement;
      if (now && now !== doc.body && now.scrollIntoView) now.scrollIntoView({ block: "nearest" });
    };
    // W-J21: narrowed (`narrow`), a team round's section he is writing in (typed text in it, or the focus in its notes box, or a note of
    // it on its way) is marked, and stays shown in the stack as its panel's content with its line saying why; it stays while there is
    // typed text in it or the focus anywhere in it (the answer to Save note or Notify the team is drawn there), and leaves after. Widened,
    // none is marked: the one he is in is the open card. The window is the stack at any width: the same code.
    var teamWriting = function (narrow, active) {
      active = active || doc.activeElement;
      list(doc.querySelectorAll("article[data-qa-team]")).forEach(function (article) {
        var typed = hasTypedText(article) || sendingIn(article);
        var inIt = Boolean(active && active !== doc.body && article.contains(active));
        var keep = narrow && (typed || (inIt && (article.hasAttribute("data-qa-writing") || active.tagName === "TEXTAREA")));
        if (keep) article.setAttribute("data-qa-writing", "");
        else article.removeAttribute("data-qa-writing");
      });
    };
    if (media && media.addEventListener) media.addEventListener("change", changed);
    // Fix-1 (F2): a card part kept while he was on it is drawn once he has left it.
    var blurred = null;
    doc.addEventListener("focusin", function () { blurred = null; });
    doc.addEventListener("focusout", function (event) {
      blurred = !event.relatedTarget && !wide() ? event.target || null : null;      // taken from it with nowhere to go, narrow (changed)
      win.setTimeout(function () {
        cardsAfter(doc);
        if (doc.querySelector("article[data-qa-writing]")) teamWriting(!wide());        // W-J21: once he has left it, it leaves
      }, 0);
    });
    // Fix-1 (F3): an answer drawn outside its own section (the page's top: "That ticket is not in the list ...") to a press from a card or
    // from the open panel, at wide width, is said where he pressed: on the card, or at the top of the panel's block, with the focus and
    // as an alert. Narrow, it is where today's page draws it.
    // The card's part he pressed from, at wide width (where its section is not shown); null otherwise. A failed press is said there too.
    cards.where = function (submitter) {
      return wide() && cardHolding(submitter) ? submitter.closest("[data-qa-card-act]") : null;
    };
    cards.away = function (form, submitter, fresh) {
      var own = form.closest ? form.closest(".qa-acts") : null;
      if (!wide() || !own || !fresh || !fresh.getAttribute || fresh.getAttribute("id") === own.getAttribute("id")) return false;
      var part = cards.where(submitter);
      if (!part && !form.closest("article[data-qa-open-card]")) return false;
      var words = list(fresh.querySelectorAll(".qa-result")).map(function (one) { return String(one.textContent).trim(); }).filter(Boolean).join(" ");
      if (!words) return false;
      var where = part || own;
      list(where.querySelectorAll("[data-qa-away]")).forEach(function (one) { one.remove(); });
      var line = doc.createElement("p");
      line.className = part ? "qa-card-said" : "qa-result";
      line.setAttribute("role", "status");              // the service's sentence, read as where the service draws it (the focus goes to it)
      line.setAttribute("tabindex", "-1");
      line.setAttribute("data-qa-away", "");
      if (part) line.setAttribute("data-qa-rest", "");     // W-J13: on a card, resting
      line.textContent = words;
      where.insertBefore(line, where.firstChild);
      line.focus();
      return true;
    };
    cards.open = open;
    cards.close = close;
    cards.changed = changed;
    return cards;
  }

  function inPlace(win, doc) {
    doc.addEventListener("click", function (event) { tabClick(event, doc, win.history); });
    var latest = 0;
    var delays = watchDelays(doc.body);
    var refresher = null;
    var over = false;                 // the latest held watch has run its course (W-H7 fix 4)
    // Whether the page asks by itself (it is the view, and has not stopped). The load's watch starts before the refresh does: until
    // then, the refresh's element says it.
    var polling = function () { return refresher ? refresher.asking() : Boolean(doc.querySelectorAll("#qa-refresh")[0]); };
    // While the page asks by itself and is not in front, the watches ask nothing either (W-H7 fix 5).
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
    // Every watch of the page ends now, and a held press says what W-H4 says of a watch that ended: reload to ask again.
    var halt = function () {
      latest += 1;
      if (waits.timer) win.clearTimeout(waits.timer);
      waits.timer = null;
      waits.task = null;
      pendingSections(doc).filter(isHeld).forEach(function (one) { watchLine(one, doc, STOPPED); });
    };
    // An answer to one of the page's own asks that says he is signed out: the whole page stops asking, whoever heard it first, and
    // says so.
    var signedOut = function (response) {
      if (!saysSignedOut(response)) return false;
      if (refresher) refresher.signedOut();
      return true;
    };
    var sectionDeps = function () {
      var frame = (framed(win) ? "&frame=1" : "") + phaseQuery(doc);       // W-J6: a block drawn again keeps the filter in its forms
      return { doc: doc, sectionUrl: function (key, held) { return "/section?key=" + encodeURIComponent(key) + (held ? "&held=1" : "") + frame; },
               DOMParser: win.DOMParser, fetch: win.fetch.bind(win), words: words, signedOut: signedOut };
    };
    // The watch's next ask. Not in front (while the page asks by itself), it is kept, not made, and made at once when the page is in
    // front again: time hidden uses up none of the watch's asks.
    var waits = { timer: null, task: null };
    var later = function (task, ms) {
      hush();
      waits.task = task;
      waits.timer = null;
      if (paused()) return;
      waits.timer = win.setTimeout(function () {             // (hiding clears it: it never runs while paused)
        if (waits.task !== task) { task(); return; }        // an earlier watch's: it sees it is not the latest and ends
        waits.timer = null;
        waits.task = null;
        task();
      }, ms);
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
    var archive = win.fetch ? startArchive(win, doc, { signedOut: signedOut }) : null;
    var cards = startCards(win, doc);
    refresher = win.fetch ? startRefresh(win, doc, watch, archive, { over: function () { return over; }, settle: settleHeld, halt: halt,
                                                                     stopped: function () { retell(); hush(); },
                                                                     lanesShown: function () { return Boolean(cards && cards.wide()); } }) : null;
    // The bubble's overlay closing: the page stops asking, the held watch included (the frame is removed a moment later).
    if (cards) cards.released = refresher ? refresher.release : null;
    if (refresher) refresher.close = function () {
      halt();
      refresher.stop();
    };
    // The foot bar is the voice only while the page asks: stopped (signed out) it says what stays true, and is left so.
    var sendDeps = function () {
      var bar = refresher && refresher.asking();
      return { doc: doc, later: function (fn, ms) { return win.setTimeout(fn, ms); },
               say: bar ? refresher.say : null, unsay: bar ? refresher.unsay : null };
    };
    var sending = function (form, submitter) {
      if (refresher) refresher.sending(form);
      return showSending(form, submitter, sendDeps());
    };
    // Run it again is a form post the browser follows (the page goes to its answer): it says it is on its way until the next page comes,
    // and a second press meanwhile is not sent. Its button is turned off a moment after the submit, once the browser has the form's
    // fields. The form is never left dead: it is his again when the page is shown again (Back from the next page, however the browser
    // kept it: a button it restored turned off is turned on), and RERUN_BACK_MS after the press if the page is still here (he stopped
    // the load, or the answer was no page). A second post is harmless: the service answers "Already asked".
    var leaving = [];
    var back = function (one) {
      var at = leaving.indexOf(one);
      if (at === -1) return;
      leaving.splice(at, 1);
      win.clearTimeout(one.timer);
      one.give();
      one.shown.end(false);
    };
    var navigate = function (event, form) {
      if (leaving.some(function (one) { return one.form === form; })) { event.preventDefault(); return; }
      var one = { form: form, shown: showSending(form, event.submitter || null, sendDeps()), give: function () {} };
      leaving.push(one);
      win.setTimeout(function () { if (leaving.indexOf(one) !== -1) one.give = turnOff(list(form.querySelectorAll("button"))); }, 0);
      one.timer = win.setTimeout(function () { back(one); }, RERUN_BACK_MS);
    };
    if (win.addEventListener) {
      win.addEventListener("pageshow", function () {
        leaving.slice().forEach(back);
        list(doc.querySelectorAll(".qa-rerun form button")).forEach(function (button) { button.disabled = false; });
      });
    }
    doc.addEventListener("submit", function (event) {
      var form = event.target;
      if (!form.matches || event.defaultPrevented) return;
      if (form.matches(".qa-rerun form")) { navigate(event, form); return; }
      if (!form.matches("form[data-qa-inplace]") || !win.fetch) return;
      event.preventDefault();
      // A card's Start or Accept is this form's button from outside it (form=...): submitInPlace turns it off with the section's own.
      submitInPlace(form, event.submitter || null, {
        FormData: win.FormData, URLSearchParams: win.URLSearchParams, DOMParser: win.DOMParser, doc: doc,
        fetch: win.fetch.bind(win), watch: watch, after: refresher ? refresher.release : null,
        elsewhere: refresher ? refresher.elsewhere : null, sending: sending, away: cards ? cards.away : null,
        where: cards ? cards.where : null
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
                       refreshPressed: refreshPressed, watchPressed: watchPressed, HELD_DELAYS_MS: HELD_DELAYS_MS, watchDelays: watchDelays,
                       busy: busy, markInFlight: markInFlight, watchLine: watchLine, WATCHING: WATCHING, STOPPED: STOPPED, RELOAD: RELOAD,
                       showTab: showTab, tabClick: tabClick, start: start, startArchive: startArchive, showSending: showSending, cardActs: cardActs };
  }
})(this);
