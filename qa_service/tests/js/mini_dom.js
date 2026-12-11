/* A small stand-in for a browser's document, for running view.js in Node against the service's own HTML. It parses what the
   service's templates write (tags, quoted attributes, text, comments, the raw text of style, script and textarea, the entities the
   templates use), and gives the element API view.js calls: attributes, children, querySelector(All) with the selectors view.js uses,
   closest, contains, insertion and removal, focus, events, and form fields with a value and a default. It is not a browser: layout
   is a rectangle a test may set (getBoundingClientRect), and nothing is fetched or run. */
"use strict";

const VOID = new Set(["area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"]);
const RAW = new Set(["script", "style", "textarea", "title"]);
const ENTITIES = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " ", middot: "·", mdash: "—", times: "×",
                   ndash: "–", hellip: "…", rarr: "→", larr: "←" };

function decode(text) {
  return String(text).replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (whole, name) => {
    if (name[0] === "#") return String.fromCodePoint(name[1] === "x" || name[1] === "X" ? parseInt(name.slice(2), 16) : parseInt(name.slice(1), 10));
    return Object.prototype.hasOwnProperty.call(ENTITIES, name) ? ENTITIES[name] : whole;
  });
}

function escapeText(text) { return String(text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }
function escapeAttr(text) { return escapeText(text).replace(/"/g, "&quot;"); }

class Node {
  // The links upward (the parent, the document) are not enumerable: a failed assertion about a node prints it with everything it can
  // reach (node's assert inspects to any depth, and marks a cycle only along one path), and with them in reach that is every path
  // through the whole document: a failing test then never ends and takes all the memory there is. Without them a node prints as its
  // own subtree, once.
  constructor(doc) {
    Object.defineProperty(this, "ownerDocument", { value: doc, writable: true, enumerable: false });
    Object.defineProperty(this, "parentNode", { value: null, writable: true, enumerable: false });
    this.childNodes = [];
    this.listeners = {};
  }
  get children() { return this.childNodes.filter((one) => one.nodeType === 1); }
  get firstElementChild() { return this.children[0] || null; }
  get firstChild() { return this.childNodes[0] || null; }
  get nextSibling() { const list = this.parentNode ? this.parentNode.childNodes : []; return list[list.indexOf(this) + 1] || null; }
  get isConnected() { let at = this; while (at.parentNode) at = at.parentNode; return at === this.ownerDocument; }
  get textContent() { return this.childNodes.map((one) => one.textContent).join(""); }
  set textContent(value) { this.childNodes.forEach((one) => { one.parentNode = null; }); this.childNodes = []; if (value !== "") this.appendChild(new Text(this.ownerDocument, String(value))); }
  _detach(child) { const i = this.childNodes.indexOf(child); if (i !== -1) this.childNodes.splice(i, 1); child.parentNode = null; }
  _adopt(child) {
    if (child.nodeType === 11) return child.childNodes.slice();
    if (child.parentNode) child.parentNode._detach(child);
    return [child];
  }
  appendChild(child) { return this.insertBefore(child, null); }
  insertBefore(child, ref) {
    const moving = this._adopt(child);
    for (const one of moving) {
      if (one.parentNode) one.parentNode._detach(one);
      const at = ref ? this.childNodes.indexOf(ref) : -1;
      if (at === -1) this.childNodes.push(one); else this.childNodes.splice(at, 0, one);
      one.parentNode = this;
      one._blurIfGone();
    }
    return child;
  }
  removeChild(child) { this._detach(child); child._blurIfGone(); return child; }
  append(...nodes) { nodes.forEach((one) => this.appendChild(typeof one === "string" ? new Text(this.ownerDocument, one) : one)); }
  prepend(...nodes) { const first = this.firstChild; nodes.forEach((one) => this.insertBefore(typeof one === "string" ? new Text(this.ownerDocument, one) : one, first)); }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  replaceWith(other) { const parent = this.parentNode; if (!parent) return; parent.insertBefore(other, this); parent.removeChild(this); }
  before(other) { if (this.parentNode) this.parentNode.insertBefore(other, this); }
  after(other) { if (this.parentNode) this.parentNode.insertBefore(other, this.nextSibling); }
  contains(other) { for (let at = other; at; at = at.parentNode) if (at === this) return true; return false; }
  _blurIfGone() {
    const doc = this.ownerDocument;
    if (doc && doc._active && !doc._active.isConnected) { const gone = doc._active; doc._active = null; doc.lost.push(gone); }
  }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  removeEventListener(type, fn) { this.listeners[type] = (this.listeners[type] || []).filter((one) => one !== fn); }
  dispatchEvent(event) {
    event.target = event.target || this;
    event.defaultPrevented = event.defaultPrevented || false;
    event.preventDefault = event.preventDefault || (() => { event.defaultPrevented = true; });
    for (let at = this; at; at = at.parentNode || (at === this.ownerDocument ? null : null)) {
      (at.listeners[event.type] || []).slice().forEach((fn) => fn.call(at, event));
      if (at === this.ownerDocument) break;
    }
    return !event.defaultPrevented;
  }
  querySelectorAll(selector) { const found = []; walk(this, (one) => { if (one !== this && matches(one, selector)) found.push(one); }); return found; }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
}

class Text extends Node {
  constructor(doc, data) { super(doc); this.nodeType = 3; this.data = data; }
  get textContent() { return this.data; }
  set textContent(value) { this.data = String(value); }
  cloneNode() { return new Text(this.ownerDocument, this.data); }
  get outerHTML() { return escapeText(this.data); }
}

class Comment extends Node {
  constructor(doc, data) { super(doc); this.nodeType = 8; this.data = data; }
  get textContent() { return ""; }
  cloneNode() { return new Comment(this.ownerDocument, this.data); }
  get outerHTML() { return "<!--" + this.data + "-->"; }
}

class Fragment extends Node {
  constructor(doc) { super(doc); this.nodeType = 11; }
}

class Element extends Node {
  constructor(doc, tag) {
    super(doc);
    this.nodeType = 1;
    this.localName = tag.toLowerCase();
    this.tagName = this.localName.toUpperCase();
    this.attrs = new Map();
    this.disabled = false;
    this.rect = null;                  // what getBoundingClientRect answers, when a test sets it
  }
  getAttribute(name) { return this.attrs.has(name) ? this.attrs.get(name) : null; }
  setAttribute(name, value) { this.attrs.set(name, String(value)); }
  removeAttribute(name) { this.attrs.delete(name); }
  hasAttribute(name) { return this.attrs.has(name); }
  get id() { return this.getAttribute("id") || ""; }
  set id(value) { this.setAttribute("id", value); }
  get className() { return this.getAttribute("class") || ""; }
  set className(value) { this.setAttribute("class", value); }
  get classList() { const el = this; return { contains: (name) => el.className.split(/\s+/).includes(name) }; }
  get type() { return this.localName === "textarea" ? "textarea" : (this.getAttribute("type") || (this.localName === "button" ? "submit" : "text")).toLowerCase(); }
  get name() { return this.getAttribute("name") || ""; }
  get open() { return this.hasAttribute("open"); }
  set open(value) { if (value) this.setAttribute("open", ""); else this.removeAttribute("open"); }
  get hidden() { return this.hasAttribute("hidden"); }
  set hidden(value) { if (value) this.setAttribute("hidden", ""); else this.removeAttribute("hidden"); }
  // A box's default is what the markup gave it; its value is what is typed, until someone sets it.
  get defaultValue() { return this.localName === "textarea" ? this.textContent : (this.getAttribute("value") || ""); }
  set defaultValue(value) { if (this.localName === "textarea") this.textContent = value; else this.setAttribute("value", value); }
  get value() { return this._value !== undefined ? this._value : this.defaultValue; }
  set value(value) { this._value = String(value); }
  get defaultChecked() { return this.hasAttribute("checked"); }
  get checked() { return this._checked !== undefined ? this._checked : this.defaultChecked; }
  set checked(value) { this._checked = Boolean(value); }
  matches(selector) { return matches(this, selector); }
  closest(selector) { for (let at = this; at && at.nodeType === 1; at = at.parentNode) if (matches(at, selector)) return at; return null; }
  focus() { const doc = this.ownerDocument; const before = doc._active; if (before === this) return; if (before) before.dispatchEvent({ type: "focusout", target: before, relatedTarget: this }); doc._active = this; this.dispatchEvent({ type: "focusin", target: this }); }
  blur() { const doc = this.ownerDocument; if (doc._active === this) { doc._active = null; this.dispatchEvent({ type: "focusout", target: this, relatedTarget: null }); } }
  click() { this.dispatchEvent({ type: "click", target: this, button: 0 }); }
  getBoundingClientRect() { return this.rect || { top: 0, bottom: 0, left: 0, right: 0, height: 0, width: 0 }; }
  // The custom properties a script sets on the element (the CSSOM's setProperty): kept, to be read back by a test.
  get style() { const el = this; el._style = el._style || new Map(); return { setProperty: (name, value) => el._style.set(name, String(value)), getPropertyValue: (name) => el._style.get(name) || "" }; }
  cloneNode(deep) {
    const made = new Element(this.ownerDocument, this.localName);
    this.attrs.forEach((value, name) => made.attrs.set(name, value));
    if (deep) this.childNodes.forEach((one) => made.appendChild(one.cloneNode(true)));
    return made;
  }
  get outerHTML() {
    let attrs = "";
    this.attrs.forEach((value, name) => { attrs += value === "" ? " " + name : " " + name + '="' + escapeAttr(value) + '"'; });
    if (VOID.has(this.localName)) return "<" + this.localName + attrs + ">";
    return "<" + this.localName + attrs + ">" + this.childNodes.map((one) => one.outerHTML).join("") + "</" + this.localName + ">";
  }
}

class Document extends Node {
  constructor() {
    super(null);
    this.ownerDocument = this;
    this.nodeType = 9;
    this.readyState = "complete";
    this.visibilityState = "visible";
    this.referrer = "";
    this._active = null;
    this.lost = [];                    // elements that held focus when they left the page: focus that moved by itself
  }
  get activeElement() { return this._active || this.body; }
  get body() { return this.querySelector("body"); }
  get documentElement() { return this.firstElementChild; }
  createElement(tag) { return new Element(this, tag); }
  createTextNode(text) { return new Text(this, text); }
  createDocumentFragment() { return new Fragment(this); }
  getElementById(id) { return this.querySelector("#" + cssId(id)); }
  importNode(node, deep) { return adopt(node.cloneNode(deep), this); }
}

function cssId(id) { return String(id).replace(/([^A-Za-z0-9_-])/g, "\\$1"); }

function adopt(node, doc) { node.ownerDocument = doc; node.childNodes.forEach((one) => adopt(one, doc)); return node; }

function walk(node, visit) { node.childNodes.forEach((one) => { if (one.nodeType === 1) { visit(one); walk(one, visit); } }); }

// --- selectors: tag, #id, .class, [attr], [attr=v], [attr^=v], :not(simple), descendant and child combinators, comma lists ---

function splitTop(text, char) {
  const parts = []; let depth = 0, quote = null, start = 0;
  for (let i = 0; i < text.length; i += 1) {
    const c = text[i];
    if (quote) { if (c === quote) quote = null; continue; }
    if (c === '"' || c === "'") quote = c;
    else if (c === "(" || c === "[") depth += 1;
    else if (c === ")" || c === "]") depth -= 1;
    else if (c === char && depth === 0) { parts.push(text.slice(start, i)); start = i + 1; }
  }
  parts.push(text.slice(start));
  return parts.map((one) => one.trim()).filter(Boolean);
}

function compound(el, text) {
  const re = /^(\*|[a-zA-Z][\w-]*)|#((?:\\.|[\w-])+)|\.([\w-]+)|\[([\w-]+)(?:([\^]?=)("([^"]*)"|'([^']*)'|[^\]]*))?\]|:not\(((?:[^()]|\([^()]*\))*)\)/y;
  let at = 0;
  while (at < text.length) {
    re.lastIndex = at;
    const m = re.exec(text);
    if (!m) throw new Error("mini_dom: selector not understood: " + text);
    at = re.lastIndex;
    if (m[1] && m[1] !== "*" && el.localName !== m[1].toLowerCase()) return false;
    if (m[2] && el.id !== m[2].replace(/\\(.)/g, "$1")) return false;
    if (m[3] && !el.className.split(/\s+/).includes(m[3])) return false;
    if (m[4]) {
      if (!el.hasAttribute(m[4])) return false;
      if (m[5]) {
        const want = m[7] !== undefined ? m[7] : m[8] !== undefined ? m[8] : m[6];
        const have = el.getAttribute(m[4]);
        if (m[5] === "=" && have !== want) return false;
        if (m[5] === "^=" && !have.startsWith(want)) return false;
      }
    }
    if (m[9] !== undefined && compound(el, m[9].trim())) return false;
  }
  return true;
}

function complex(el, text) {
  const tokens = text.replace(/\s*>\s*/g, " > ").split(/\s+/).filter(Boolean);
  const test = (node, index) => {
    if (!node || node.nodeType !== 1 || !compound(node, tokens[index])) return false;
    if (index === 0) return true;
    if (tokens[index - 1] === ">") return test(node.parentNode, index - 2);
    for (let up = node.parentNode; up && up.nodeType === 1; up = up.parentNode) if (test(up, index - 1)) return true;
    return false;
  };
  return test(el, tokens.length - 1);
}

function matches(el, selector) { return el.nodeType === 1 && splitTop(selector, ",").some((one) => complex(el, one)); }

// --- the parser ---

function parse(html, doc) {
  const root = doc.createDocumentFragment();
  const stack = [root];
  const top = () => stack[stack.length - 1];
  let i = 0;
  const text = String(html);
  while (i < text.length) {
    if (text.startsWith("<!--", i)) {
      const end = text.indexOf("-->", i + 4);
      top().appendChild(new Comment(doc, text.slice(i + 4, end === -1 ? text.length : end)));
      i = end === -1 ? text.length : end + 3;
    } else if (text.startsWith("<!", i)) {
      i = text.indexOf(">", i) + 1 || text.length;
    } else if (text.startsWith("</", i)) {
      const end = text.indexOf(">", i);
      const name = text.slice(i + 2, end).trim().toLowerCase();
      for (let k = stack.length - 1; k > 0; k -= 1) {
        if (stack[k].localName === name) { stack.length = k; break; }
      }
      i = end + 1;
    } else if (text[i] === "<" && /[a-zA-Z]/.test(text[i + 1] || "")) {
      const tag = /^<([a-zA-Z][\w-]*)/.exec(text.slice(i));
      const el = doc.createElement(tag[1]);
      let at = i + tag[0].length;
      const attr = /\s*([^\s"'>\/=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?/y;
      for (;;) {
        attr.lastIndex = at;
        const ws = /\s*(\/?>)/y; ws.lastIndex = at;
        const close = ws.exec(text);
        if (close) { at = ws.lastIndex; break; }
        const m = attr.exec(text);
        if (!m) { at = text.indexOf(">", at) + 1; break; }
        el.attrs.set(m[1].toLowerCase(), decode(m[2] !== undefined ? m[2] : m[3] !== undefined ? m[3] : m[4] !== undefined ? m[4] : ""));
        at = attr.lastIndex;
      }
      top().appendChild(el);
      i = at;
      if (RAW.has(el.localName)) {
        const end = text.toLowerCase().indexOf("</" + el.localName, i);
        const raw = text.slice(i, end === -1 ? text.length : end);
        if (raw) el.appendChild(new Text(doc, el.localName === "textarea" || el.localName === "title" ? decode(raw.replace(/^\n/, "")) : raw));
        i = end === -1 ? text.length : text.indexOf(">", end) + 1;
      } else if (!VOID.has(el.localName)) {
        stack.push(el);
      }
    } else {
      const next = text.indexOf("<", i + 1);
      const chunk = text.slice(i, next === -1 ? text.length : next);
      top().appendChild(new Text(doc, decode(chunk)));
      i = next === -1 ? text.length : next;
    }
  }
  return root;
}

// A whole page: the document of the service's HTML.
function page(html) {
  const doc = new Document();
  const root = parse(html, doc);
  root.childNodes.slice().forEach((one) => doc.appendChild(one));
  if (!doc.body) throw new Error("mini_dom: the page has no body");
  return doc;
}

// What DOMParser.parseFromString gives: a document whose body holds what was parsed.
class DOMParser {
  parseFromString(html) {
    const doc = new Document();
    const htmlEl = doc.createElement("html");
    const body = doc.createElement("body");
    htmlEl.appendChild(body);
    doc.appendChild(htmlEl);
    parse(html, doc).childNodes.slice().forEach((one) => body.appendChild(one));
    return doc;
  }
}

module.exports = { page, DOMParser, Document, Element, parse };
