"""Text from the board drawn as Markdown: a block parser, then an inline parser, then one writer that escapes as it writes.

The text is never trusted. Nothing in it becomes markup except what this module makes, and what it makes is a fixed set of tags with
a fixed set of attributes whose values are constants, a whole number, or an address `text.link_target` has passed. Text is escaped at
the point it is written; there is no step where text is turned into markup and then repaired. HTML in the text is text.

Tags that can be written: p br hr h1-h6 strong em del code pre ul ol li blockquote table thead tbody tr th td div a span details summary.
Attributes: `class` (one of a fixed list), `href`/`target`/`rel` on a link, `start` (a whole number) on `ol`, `role` and `aria-label`
(constants) on the box of a task.

What is drawn: headings, bold, italic, strikethrough, lists and numbered lists with nesting, task boxes (shown, never controls),
quotes, inline code, fenced code, tables, rules, links, images (as links, never loaded) and a ticket identifier with the project's
prefix (a link to the ticket). What is not: HTML, reference-style links and their definitions, indented code, setext headings, footnotes.
All of them stay as the characters written.

Bounds: a text over MAX_CHARS is drawn in part; containers (quotes, list items) and emphasis nested deeper than MAX_DEPTH are shown as
written; a table over MAX_COLUMNS or MAX_ROWS is shown as written; each says so in a sentence. The block parser recurses only to
MAX_DEPTH, the inline parser does not recurse, and any error while drawing shows the whole text escaped (never a 500).
"""
from __future__ import annotations

import re
import string
import unicodedata
from bisect import bisect_right
from typing import Any, Dict, List, Optional, Tuple

from markupsafe import Markup, escape

from . import text as address_rule
from .board import api_base

MAX_CHARS = 60000
MAX_DEPTH = 6
MAX_COLUMNS = 20
MAX_ROWS = 300
# The board's own rendering is not known from here; an agent that types a single newline means a new line.
SINGLE_NEWLINE_IS_BREAK = True

SIZE_SENTENCE = "This text is longer than %d characters, so only the first part is shown. Open the ticket to read all of it." % MAX_CHARS
NESTING_SENTENCE = "Some of this text is nested more than %d levels deep, so that part is shown as it was written." % MAX_DEPTH
TABLE_SENTENCE = "A table here is wider than %d columns or longer than %d rows, so it is shown as it was written." % (MAX_COLUMNS, MAX_ROWS)
FALLBACK_SENTENCE = "This text could not be drawn as Markdown, so it is shown as it was written."
FOLD_SUMMARY = "Show all of it"
# A text this long is shown cut at a block boundary, with a fold that opens the whole (the view asks for it with `fold`).
FOLD_CHARS = 1500

_PUNCTUATION = frozenset(string.punctuation)
_ASCII_DIGITS = "0123456789"
_TICKS = re.compile(r"`+")
_RUN = re.compile(r"\*+|_+|~+")
_PIPE = re.compile(r"(?<!\\)\|")
_DESTINATION = re.compile(r"\(\s*([^\s()<>]{1,2000})(?:\s+\"[^\"\n]{0,200}\")?\s*\)")
_CUT_ADDRESS = re.compile(r"[\[\]*~]")
_SPECIAL = re.compile(r"[\\`*_~<\[\]!\n]|https://", re.IGNORECASE)
_SPECIAL_TEXT = re.compile(r"\n|https://", re.IGNORECASE)
_LINK_OPEN = '<a href="%s" target="_blank" rel="noopener noreferrer"%s>'
_IMAGE_CLASS = ' class="qa-image"'


def _e(value: str) -> str:
    return str(escape(value))


def _is_punctuation(char: str) -> bool:
    return unicodedata.category(char)[0] in "PS"


# ---------------------------------------------------------------------------------------------------------------- inline

class _Delim:
    """A run of `*`, `_` or `~` that may open or close emphasis, in a doubly linked list of the runs still in play."""
    __slots__ = ("char", "count", "orig", "can_open", "can_close", "prev", "next", "opens", "closes")

    def __init__(self, char: str, count: int, can_open: bool, can_close: bool):
        self.char, self.count, self.orig, self.can_open, self.can_close = char, count, count, can_open, can_close
        self.prev: Optional[_Delim] = None
        self.next: Optional[_Delim] = None
        self.opens: List[str] = []      # tags opened by this run, innermost first
        self.closes: List[str] = []     # tags closed by this run, innermost first


class _Bracket:
    """A `[` or `![`: literal text unless a `]` and a good address follow, then it opens a link."""
    __slots__ = ("image", "after", "href")

    def __init__(self, image: bool, after: _Delim):
        self.image, self.after, self.href = image, after, ""

    @property
    def literal(self) -> str:
        return "![" if self.image else "["


def _looks_like_an_address(words: str) -> bool:
    if not words or len(words) > 300 or " " in words:
        return False
    lower = words.lower()
    if "://" in lower or lower.startswith("www."):
        return True
    parts = lower.split("/")[0].split(".")
    return (len(parts) >= 2 and all(one and all(ch.isalnum() or ch == "-" for ch in one) for one in parts)
            and parts[-1].isalpha() and len(parts[-1]) >= 2)


def _same_place(words: str, href: str) -> bool:
    def bare(one: str) -> str:
        one = one.strip().lower()
        for scheme in ("https://", "http://"):
            if one.startswith(scheme):
                one = one[len(scheme):]
        return one.rstrip("/")
    return bare(words) == bare(href)


class _Scan:
    """One run of inline text into a flat list of items (text, runs, code, breaks, addresses, brackets), then into HTML."""

    def __init__(self, draw: "_Draw", source: str):
        self.draw, self.source = draw, source
        self.items: List[Any] = []
        self.root = _Delim("", 0, False, False)
        self.tail = self.root
        self.brackets: List[_Bracket] = []
        self.dead_below = 0           # link openers below this depth of the stack are no longer open: a link is not made inside a link
        self.ticks: Optional[Dict[int, List[int]]] = None

    # -- scanning
    def run(self) -> str:
        s, n, items = self.source, len(self.source), self.items
        special = _SPECIAL if self.draw.marks else _SPECIAL_TEXT
        pos = 0
        while pos < n:
            found = special.search(s, pos)
            if found is None:
                items.append(s[pos:])
                break
            start = found.start()
            if start > pos:
                items.append(s[pos:start])
            char = s[start]
            if char == "\n":
                items.append(("br",) if SINGLE_NEWLINE_IS_BREAK else " ")
                pos = start + 1
            elif char in "hH":
                pos = self._bare_address(start)
            elif char == "\\":
                if start + 1 < n and s[start + 1] in _PUNCTUATION:
                    items.append(s[start + 1])
                    pos = start + 2
                else:
                    items.append("\\")
                    pos = start + 1
            elif char == "`":
                pos = self._code(start)
            elif char in "*_~":
                pos = self._run(start)
            elif char == "<":
                pos = self._autolink(start)
            elif char == "!":
                if s.startswith("[", start + 1):
                    self._open_bracket(True)
                    pos = start + 2
                else:
                    items.append("!")
                    pos = start + 1
            elif char == "[":
                self._open_bracket(False)
                pos = start + 1
            else:   # "]"
                pos = self._close_bracket(start)
        self._emphasis(self.root)
        return self._write()

    def _bare_address(self, start: int) -> int:
        s = self.source
        if start and s[start - 1].isalnum():
            self.items.append(s[start])
            return start + 1
        found = address_rule._ADDRESS.match(s, start)
        if found is None:
            self.items.append(s[start:start + 8])
            return start + 8
        written = found.group(0)
        cut = _CUT_ADDRESS.search(written)
        if cut:
            written = written[:cut.start()]
        address, _ = address_rule._without_the_punctuation(written)
        address, _ = address_rule._without_the_punctuation(address.rstrip("_"))
        if address_rule.link_target(address):
            self.items.append(("addr", address))
        else:
            self.items.append(address)
        return start + len(address)

    def _code(self, start: int) -> int:
        s = self.source
        length = _TICKS.match(s, start).end() - start
        if self.ticks is None:
            self.ticks = {}
            for one in _TICKS.finditer(s):
                self.ticks.setdefault(one.end() - one.start(), []).append(one.start())
        runs = self.ticks.get(length, [])
        at = bisect_right(runs, start)
        if at == len(runs):
            self.items.append("`" * length)
            return start + length
        end = runs[at]
        inside = s[start + length:end].replace("\n", " ")
        if len(inside) > 2 and inside[0] == " " and inside[-1] == " " and inside.strip(" "):
            inside = inside[1:-1]
        self.items.append(("code", inside))
        return end + length

    def _run(self, start: int) -> int:
        s = self.source
        found = _RUN.match(s, start)
        end = found.end()
        char, count = s[start], end - start
        before = s[start - 1] if start else " "
        after = s[end] if end < len(s) else " "
        if char == "~" and count != 2:
            self.items.append(s[start:end])
            return end
        space_before, space_after = before.isspace(), after.isspace()
        punct_before, punct_after = _is_punctuation(before), _is_punctuation(after)
        left = not space_after and (not punct_after or space_before or punct_before)
        right = not space_before and (not punct_before or space_after or punct_after)
        if char == "_":
            can_open, can_close = left and (not right or punct_before), right and (not left or punct_after)
        else:
            can_open, can_close = left, right
        if not (can_open or can_close):
            self.items.append(s[start:end])
            return end
        one = _Delim(char, count, can_open, can_close)
        one.prev, self.tail.next, self.tail = self.tail, one, one
        self.items.append(one)
        return end

    def _autolink(self, start: int) -> int:
        s = self.source
        if s[start + 1:start + 9].lower() == "https://":
            end = s.find(">", start + 1, start + 2002)
            if end > 0 and address_rule.link_target(s[start + 1:end]):
                self.items.append(("addr", s[start + 1:end]))
                return end + 1
        self.items.append("<")
        return start + 1

    def _open_bracket(self, image: bool) -> None:
        one = _Bracket(image, self.tail)
        self.brackets.append(one)
        self.items.append(one)

    def _pop_bracket(self) -> _Bracket:
        one = self.brackets.pop()
        self.dead_below = min(self.dead_below, len(self.brackets))
        return one

    def _close_bracket(self, start: int) -> int:
        if not self.brackets:
            self.items.append("]")
            return start + 1
        one = self.brackets[-1]
        if len(self.brackets) - 1 < self.dead_below and not one.image:
            self._pop_bracket()
            self.items.append("]")
            return start + 1
        found = _DESTINATION.match(self.source, start + 1)
        href = address_rule.link_target(found.group(1), self.draw.board) if found else ""
        if not href:
            self._pop_bracket()
            self.items.append("]")
            return start + 1
        self._emphasis(one.after)
        one.href = href
        self.items.append(("lclose", one))
        self._pop_bracket()
        if not one.image:
            self.dead_below = len(self.brackets)
        return found.end()

    # -- emphasis: the CommonMark delimiter-stack rules, with a floor per kind of closer so no run is looked at twice
    def _unlink(self, one: _Delim) -> None:
        one.prev.next = one.next
        if one.next is not None:
            one.next.prev = one.prev

    def _emphasis(self, after: _Delim) -> None:
        floors: Dict[Tuple[str, bool, int], Optional[_Delim]] = {}
        closer = after.next
        while closer is not None:
            if not closer.can_close:
                closer = closer.next
                continue
            key = (closer.char, closer.can_open, closer.orig % 3)
            floor = floors.get(key, after)
            opener = closer.prev
            while opener is not None and opener is not floor and opener is not after:
                if (opener.char == closer.char and opener.can_open
                        and not ((opener.can_close or closer.can_open) and (opener.orig + closer.orig) % 3 == 0
                                 and not (opener.orig % 3 == 0 and closer.orig % 3 == 0))):
                    break
                opener = opener.prev
            if opener is None or opener is after or opener is floor:
                floors[key] = closer.prev
                following = closer.next
                if not closer.can_open:
                    self._unlink(closer)
                closer = following
                continue
            if closer.char == "~":
                use, tag = 2, "del"
            elif opener.count >= 2 and closer.count >= 2:
                use, tag = 2, "strong"
            else:
                use, tag = 1, "em"
            opener.count -= use
            closer.count -= use
            opener.opens.append(tag)
            closer.closes.append(tag)
            opener.next, closer.prev = closer, opener      # what was between them is inside the new tag: out of play
            if opener.count == 0:
                self._unlink(opener)
            if closer.count == 0:
                following = closer.next
                self._unlink(closer)
                closer = following
        after.next = None
        self.tail = after

    # -- writing
    def _write(self) -> str:
        draw = self.draw
        out: List[str] = []
        tags: List[Tuple[str, bool]] = []
        shown = 0
        link: Optional[Dict[str, Any]] = None
        link_depth = 0

        def words(value: str) -> None:
            if link is not None:
                link["words"].append(value)

        def text(value: str) -> None:
            words(value)
            if draw.ident is not None and link is None:
                after = 0
                for one in draw.ident.finditer(value):
                    target = address_rule.link_target("/%s/issues/%s" % (draw.prefix, one.group(0)), draw.board)
                    if target:
                        out.append(_e(value[after:one.start()]))
                        out.append(_LINK_OPEN % (_e(target), "") + _e(one.group(0)) + "</a>")
                        after = one.end()
                out.append(_e(value[after:]))
            else:
                out.append(_e(value))

        for item in self.items:
            if isinstance(item, str):
                text(item)
            elif isinstance(item, _Delim):
                for _ in item.closes:
                    tag, emitted = tags.pop()
                    if emitted:
                        out.append("</%s>" % tag)
                        shown -= 1
                text(item.char * item.count)
                for tag in reversed(item.opens):
                    emitted = shown < MAX_DEPTH
                    if emitted:
                        out.append("<%s>" % tag)
                        shown += 1
                    else:
                        draw.note(NESTING_SENTENCE)
                    tags.append((tag, emitted))
            elif isinstance(item, _Bracket):
                if not item.href:
                    text(item.literal)
                    continue
                link_depth += 1
                if link_depth == 1:
                    link = {"mark": len(out), "words": [], "show": draw.links}
                    if draw.links:
                        out.append(_LINK_OPEN % (_e(item.href), _IMAGE_CLASS if item.image else ""))
            elif item[0] == "lclose":
                link_depth -= 1
                if link_depth == 0 and link is not None:
                    written = "".join(link["words"])
                    if item[1].image and not written.strip():
                        out.append("image")
                    if link["show"]:
                        out.append("</a>")
                        if not item[1].image and _looks_like_an_address(written.strip()) and not _same_place(written, item[1].href):
                            out.append(' <span class="qa-where">goes to %s</span>' % _e(item[1].href))
                    link = None
            elif item[0] == "code":
                words(item[1])
                out.append("<code>%s</code>" % _e(item[1]))
            elif item[0] == "br":
                words(" ")
                out.append("<br>")
            else:   # "addr"
                if link_depth == 0 and draw.links:
                    out.append(_LINK_OPEN % (_e(item[1]), "") + _e(item[1]) + "</a>")
                else:
                    text(item[1])
        while tags:
            tag, emitted = tags.pop()
            if emitted:
                out.append("</%s>" % tag)
        return "".join(out)


# ---------------------------------------------------------------------------------------------------------------- blocks

def _leading(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _fence_open(line: str):
    body = line.lstrip(" \t")
    if body[:3] not in ("```", "~~~"):
        return None
    char = body[0]
    run = len(body) - len(body.lstrip(char))
    if char == "`" and "`" in body[run:]:
        return None
    return char, run


def _fence_close(line: str, char: str, run: int) -> bool:
    body = line.strip()
    return len(body) >= run and body[0] == char and not body.strip(char)


def _heading(body: str):
    level = len(body) - len(body.lstrip("#"))
    if not 1 <= level <= 6:
        return None
    rest = body[level:]
    if rest and rest[0] != " ":
        return None
    words = rest.strip()
    bare = len(words.rstrip("#"))
    if bare != len(words) and (bare == 0 or words[bare - 1] == " "):
        words = words[:bare].rstrip()
    return level, words


def _is_rule(body: str) -> bool:
    body = body.strip()
    return len(body) >= 3 and body[0] in "-*_" and not body.replace(" ", "").strip(body[0]) and body.count(body[0]) >= 3


def _marker(line: str):
    """(indent, kind, number, content offset, first line of content) of a list item's first line, or None."""
    indent = _leading(line)
    body = line[indent:]
    if not body:
        return None
    number: Optional[int] = None
    if body[0] in "-*+":
        kind, width = body[0], 1
    else:
        digits = len(body) - len(body.lstrip(_ASCII_DIGITS))
        if not 1 <= digits <= 9 or digits >= len(body) or body[digits] not in ".)":
            return None
        kind, width, number = body[digits], digits + 1, int(body[:digits])
    after = body[width:]
    if after and after[0] != " ":
        return None
    if not after.strip():
        return indent, kind, number, indent + width + 1, ""
    spaces = len(after) - len(after.lstrip(" "))
    if spaces > 4:
        return indent, kind, number, indent + width + 1, after[1:]
    return indent, kind, number, indent + width + spaces, after[spaces:]


def _row(line: str) -> List[str]:
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    return [one.strip().replace("\\|", "|") for one in _PIPE.split(body)]


def _alignments(line: str):
    if "|" not in line:
        return None
    found = []
    for cell in _row(line):
        left, right = cell.startswith(":"), cell.endswith(":") and len(cell) > 1
        core = cell[1 if left else 0:len(cell) - (1 if right else 0)]
        if not core or core.strip("-"):
            return None
        found.append("center" if left and right else "left" if left else "right" if right else "")
    return found


def _starts_block(line: str) -> bool:
    """Whether a line begins something that is not a paragraph's next line (a list item counts only when it starts at 1 or with a bullet)."""
    if _leading(line) > 3:
        return False
    body = line.lstrip(" ")
    if not body:
        return False
    if _fence_open(line) or body[0] == ">" or _is_rule(body) or (body[0] == "#" and _heading(body)):
        return True
    found = _marker(line)
    return bool(found and found[4].strip() and (found[2] is None or found[2] == 1))


def _gap(content: List[str]) -> bool:
    """Whether an item holds a blank line followed by another block of its own (not inside a fence): its list is loose."""
    fence = None
    for at, line in enumerate(content):
        if fence:
            if _fence_close(line, *fence):
                fence = None
        elif line.strip():
            fence = _fence_open(line)
        elif at + 1 < len(content) and content[at + 1].strip() and not content[at + 1].startswith(" "):
            return True
    return False


class _Draw:
    def __init__(self, level: int, board: str, prefix: str, links: bool, marks: bool):
        self.level, self.board, self.prefix, self.links, self.marks = level, board, prefix, links, marks
        self.notes: List[str] = []
        self.ident = None
        if links and board and prefix:
            self.ident = re.compile(r"(?<![\w-])" + re.escape(prefix) + r"-[0-9]{1,9}(?![\w-])")

    def note(self, sentence: str) -> None:
        if sentence not in self.notes:
            self.notes.append(sentence)

    def inline(self, value: str) -> str:
        return _Scan(self, value).run()

    def whole(self, value: str) -> str:
        return self.blocks(value.split("\n"), 0)

    def plain(self, lines: List[str]) -> str:
        return '<p class="qa-plain">%s</p>' % _e("\n".join(lines))

    def blocks(self, lines: List[str], depth: int, tight: bool = False, lead: str = "") -> str:
        out: List[str] = []
        i, n = 0, len(lines)
        while i < n:
            line = lines[i]
            if not line.strip():
                i += 1
                continue
            indent = _leading(line)
            body = line[indent:]
            fence = _fence_open(line) if indent <= 3 else None
            if fence:
                char, run = fence
                j = i + 1
                while j < n and not _fence_close(lines[j], char, run):
                    j += 1
                code = [one[min(indent, _leading(one)):] for one in lines[i + 1:j]]
                out.append("<pre><code>%s</code></pre>" % _e("\n".join(code)))
                i = j + 1
                continue
            if indent <= 3 and body[0] == "#" and _heading(body):
                level, words = _heading(body)
                tag = "h%d" % min(6, self.level + level)
                out.append("<%s>%s</%s>" % (tag, self.inline(words), tag))
                i += 1
                continue
            if indent <= 3 and _is_rule(body):
                out.append("<hr>")
                i += 1
                continue
            if indent <= 3 and (body[0] == ">" or _marker(line)) and depth >= MAX_DEPTH:
                self.note(NESTING_SENTENCE)
                out.append(self.plain(lines[i:]))
                break
            if indent <= 3 and body[0] == ">":
                inner = []
                while i < n and _leading(lines[i]) <= 3 and lines[i].lstrip(" ").startswith(">"):
                    content = lines[i].lstrip(" ")[1:]
                    inner.append(content[1:] if content.startswith(" ") else content)
                    i += 1
                out.append("<blockquote>%s</blockquote>" % self.blocks(inner, depth + 1))
                continue
            first = _marker(line) if indent <= 3 else None
            if first:
                i = self._list(lines, i, first, depth, out)
                continue
            if "|" in line and i + 1 < n and _alignments(lines[i + 1]) is not None and len(_row(line)) == len(_alignments(lines[i + 1])):
                i = self._table(lines, i, out)
                continue
            j = i + 1
            while j < n and lines[j].strip() and not _starts_block(lines[j]):
                j += 1
            words = self.inline("\n".join(one.strip() for one in lines[i:j]))
            if lead:
                words, lead = lead + " " + words, ""
            out.append(words if tight else "<p>%s</p>" % words)
            i = j
        if lead:
            out.insert(0, lead)
        return "".join(out)

    def _list(self, lines: List[str], i: int, first, depth: int, out: List[str]) -> int:
        n = len(lines)
        kind, number = first[1], first[2]
        items: List[Tuple[List[str], str]] = []
        loose = False
        while i < n:
            found = _marker(lines[i])
            if found is None or found[0] > 3 or found[1] != kind:
                break
            offset, rest = found[3], found[4]
            lead = ""
            if rest[:3] in ("[ ]", "[x]", "[X]") and (len(rest) == 3 or rest[3] == " "):
                done = rest[1] != " "
                lead = '<span class="qa-task" role="img" aria-label="%s">%s</span>' % ("done" if done else "not done", "☑" if done else "☐")
                rest = rest[4:]
            content = [rest]
            j = i + 1
            while j < n:
                line = lines[j]
                if not line.strip():
                    content.append("")
                elif _leading(line) >= offset:
                    content.append(line[offset:])
                elif content[-1].strip() and not _starts_block(line) and _marker(line) is None:
                    content.append(line.lstrip())
                else:
                    break
                j += 1
            blanks = 0
            while content and not content[-1].strip():
                content.pop()
                blanks += 1
            if not content:
                content = [""]
            following = _marker(lines[j]) if j < n else None
            more = following is not None and following[1] == kind and following[0] <= 3
            loose = loose or _gap(content) or (blanks > 0 and more)
            items.append((content, lead))
            i = j
        start = ' start="%d"' % number if number is not None and number != 1 else ""
        tag = "ol" if number is not None else "ul"
        out.append("<%s%s>" % (tag, start))
        for content, lead in items:
            out.append("<li>%s</li>" % self.blocks(content, depth + 1, tight=not loose, lead=lead))
        out.append("</%s>" % tag)
        return i

    def _table(self, lines: List[str], i: int, out: List[str]) -> int:
        n = len(lines)
        heads, aligns = _row(lines[i]), _alignments(lines[i + 1])
        j = i + 2
        rows = []
        while j < n and lines[j].strip() and not _starts_block(lines[j]):
            if len(rows) <= MAX_ROWS:
                rows.append(_row(lines[j])[:len(heads)])
            j += 1
        if len(heads) > MAX_COLUMNS or len(rows) > MAX_ROWS:
            self.note(TABLE_SENTENCE)
            out.append(self.plain(lines[i:j]))
            return j

        def cells(tag: str, values: List[str]) -> str:
            values = values + [""] * (len(heads) - len(values))
            return "<tr>%s</tr>" % "".join(
                "<%s%s>%s</%s>" % (tag, ' class="qa-%s"' % aligns[at] if aligns[at] else "", self.inline(value), tag)
                for at, value in enumerate(values))
        out.append('<div class="qa-table"><table><thead>%s</thead><tbody>%s</tbody></table></div>'
                   % (cells("th", heads), "".join(cells("td", one) for one in rows)))
        return j


# ---------------------------------------------------------------------------------------------------------------- entry

def _boundaries(value: str) -> List[int]:
    """Where a text may be cut: the end of the last line of a block, at a blank line, never inside a fence."""
    found: List[int] = []
    fence = None
    offset = 0
    last_content_end = -1
    for line in value.split("\n"):
        if fence:
            if _fence_close(line, *fence):
                fence = None
        elif not line.strip():
            if last_content_end >= 0:
                found.append(last_content_end)
                last_content_end = -1
        else:
            fence = _fence_open(line)
        if line.strip():
            last_content_end = offset + len(line)
        offset += len(line) + 1
    return found


def cut_before_rendering(value: str, limit: int) -> str:
    """The first part of `value` for a fold: cut at the last block boundary within `limit`, else at the first one after it, else not cut.
    A boundary is a blank line outside a fence, so no fence, table, link or emphasis run is split. Cut here, before the text is drawn."""
    if len(value) <= limit:
        return value
    boundaries = _boundaries(value)
    within = [one for one in boundaries if one <= limit]
    if within:
        return value[:within[-1]]
    return value[:boundaries[0]] if boundaries else value


def _cut_to_size(value: str) -> str:
    boundaries = [one for one in _boundaries(value) if one <= MAX_CHARS]
    if boundaries:
        return value[:boundaries[-1]]
    newline = value.rfind("\n", 0, MAX_CHARS)
    return value[:newline] if newline > 0 else value[:MAX_CHARS]


def render(value: Any, level: int = 3, board: Any = "", prefix: Any = "", links: bool = True, fold: Optional[int] = None,
           inline: bool = False, marks: bool = True):
    """`value` drawn as Markdown. `level` is the level of the heading of the section it sits in: a heading in the text is drawn below it
    (capped at h6). `board` is the board's address, for a root-relative link and for a ticket identifier with `prefix`. `links` False
    draws link words and image words as text, drops the address, and links nothing. `fold` is a number of characters: a longer text
    is drawn cut at a block boundary, followed by a fold that opens the whole. `inline` draws one line of marks without blocks.
    `marks` False draws only addresses. Never raises: an error shows the text escaped, with a sentence saying so."""
    written = "" if value is None else value if isinstance(value, str) else str(value)
    written = written.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "�")
    if "\t" in written:
        written = "\n".join(one.expandtabs(4) for one in written.split("\n"))
    draw = _Draw(level if isinstance(level, int) else 3, api_base(str(board or "")), str(prefix or ""), bool(links), bool(marks))
    try:
        if inline:
            html = draw.inline(" ".join(written.split()))
        else:
            if len(written) > MAX_CHARS:
                written = _cut_to_size(written)
                draw.note(SIZE_SENTENCE)
            html = ""
            if written.strip():
                head = cut_before_rendering(written, fold) if fold else written
                if head.rstrip() != written.rstrip():
                    html = (draw.whole(head) + '<details class="qa-more"><summary>%s</summary>%s</details>'
                            % (FOLD_SUMMARY, draw.whole(written)))
                else:
                    html = draw.whole(written)
            html += "".join('<p class="qa-bound">%s</p>' % _e(one) for one in draw.notes)
    except Exception:   # RecursionError included: whatever goes wrong, the text is shown, escaped, and never a 500
        html = '<p class="qa-plain">%s</p><p class="qa-bound">%s</p>' % (_e(written[:MAX_CHARS]), _e(FALLBACK_SENTENCE))
    return Markup(html)   # the one place in the service where text drawn from the board is marked safe: everything in `html` was escaped as written
