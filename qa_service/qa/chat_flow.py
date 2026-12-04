"""The board chat's touching side (W-H5): whether it is drawn, the tickets read from the project's own board (kept briefly, per
project), how many answers are open at once, and the streamed answer itself. What to send and what to say is decided in chat.py.

A streamed answer holds one of the server's worker threads for as long as it runs. So open answers are bounded, per project and in
all, to leave threads for the pages (at most half of cli.THREADS answering a chat, and half of that per project: 4 and 2 with 8
threads, 2 and 1 with 4), an answer is stopped after chat.ANSWER_BUDGET_S, and when the browser goes away the server closes the
answer, which closes the model's stream and frees the thread. The server learns that the browser has gone only when a write to it
fails, so a model that is silent then holds the thread and the slot until its next pieces or the limit, whichever comes first.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from . import chat, comments, model as m, wellformed
from .answer import Deadline
from .cli import THREADS
from .times import parse_time

log = logging.getLogger("qa")

MAX_OPEN_TOTAL = max(1, THREADS // 2)
MAX_OPEN_PER_PROJECT = max(1, MAX_OPEN_TOTAL // 2)
# How a message is recorded when it did not end as one of model.ENDINGS.
GONE = "gone"            # the browser went away before the answer was whole
STOPPED = "stopped"      # the answer took longer than chat.ANSWER_BUDGET_S


def drawn(project) -> bool:
    """The bubble is drawn, and the chat answers, only when the project has a chat key."""
    return bool(project.secrets.chat_key)


def day_of(now: float) -> str:
    """The UTC day a message counts against the ceiling."""
    return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")


class ChatState:
    """What the chat holds in the process: the open answers and the tickets read lately, each per project. Nothing of one project
    is ever looked up for another: every key starts with the project's name."""

    def __init__(self, monotonic: Callable[[], float]):
        self._monotonic = monotonic
        self._lock = threading.Lock()
        self._open: Dict[str, int] = {}
        self._tickets: Dict[Tuple[str, str], Tuple[float, chat.Read]] = {}

    def take(self, project: str) -> bool:
        with self._lock:
            if sum(self._open.values()) >= MAX_OPEN_TOTAL or self._open.get(project, 0) >= MAX_OPEN_PER_PROJECT:
                return False
            self._open[project] = self._open.get(project, 0) + 1
            return True

    def give_back(self, project: str) -> None:
        with self._lock:
            self._open[project] = max(0, self._open.get(project, 0) - 1)

    def open_count(self, project: Optional[str] = None) -> int:
        with self._lock:
            return sum(self._open.values()) if project is None else self._open.get(project, 0)

    def cached(self, project: str, identifier: str) -> Optional[chat.Read]:
        now = self._monotonic()
        with self._lock:
            for key in [key for key, (at, _) in self._tickets.items() if now - at > chat.TICKET_CACHE_S]:
                del self._tickets[key]
            found = self._tickets.get((project, identifier))
        return found[1] if found else None

    def keep(self, project: str, read: chat.Read) -> None:
        with self._lock:
            self._tickets[(project, read.identifier)] = (self._monotonic(), read)


def _author(comment: Mapping) -> str:
    kind = comments.author_kind(comment)
    return {"agent": "an agent", "user": "a person"}.get(kind or "", "")


def _read_one(board, identifier: str, known_id: Optional[str], company: str) -> chat.Read:
    """One ticket of the project's own board, by the id the kept list holds for it, else by its identifier. It counts only when the
    board's answer is that very identifier (and, where the row names one, the project's company)."""
    answer = board.issue(known_id or identifier)
    if not answer.ok:
        return chat.Read(identifier, chat.NOT_FOUND if answer.status == 404 else chat.UNREADABLE)
    row = answer.value
    owner = row.get("companyId")
    issue_id = row.get("id")
    if row.get("identifier") != identifier or (isinstance(owner, str) and owner != company) or not isinstance(issue_id, str) or not issue_id:
        return chat.Read(identifier, chat.NOT_FOUND)
    title = row.get("title") if isinstance(row.get("title"), str) else ""
    description = row.get("description") if isinstance(row.get("description"), str) else ""
    listed = board.comments(issue_id, newest=chat.COMMENTS_READ)
    if not listed.ok:
        return chat.Read(identifier, chat.FOUND, title=title, description=description, comment_unread=True)
    live = [one for one in listed.value if isinstance(one, Mapping) and not one.get("deletedAt") and isinstance(one.get("body"), str)]
    newest = comments.newest(live)
    if newest is None:
        return chat.Read(identifier, chat.FOUND, title=title, description=description)
    at = newest.get("createdAt")
    return chat.Read(identifier, chat.FOUND, title=title, description=description, comment=newest["body"], comment_by=_author(newest),
                     comment_at=at if isinstance(at, str) and parse_time(at) is not None else "")


def read_tickets(project, own: Sequence[str], other: Sequence[str], snapshot, services, state: ChatState) -> List[chat.Read]:
    """For each identifier the conversation names: what the project's own board says of it, read with the project's board key (or
    kept from a read made in the last chat.TICKET_CACHE_S), the first chat.MAX_TICKETS only. Another prefix is never asked for."""
    name, company = project.registration.project, project.registration.board.company
    ids = chat.ids_in(snapshot)
    reads: List[chat.Read] = []
    board = None
    for index, identifier in enumerate(own):
        if index >= chat.MAX_TICKETS:
            reads.append(chat.Read(identifier, chat.OVER_LIMIT))
            continue
        kept = state.cached(name, identifier)
        if kept is not None:
            reads.append(kept)
            continue
        if board is None:
            board = services.board_for(project, Deadline(chat.BOARD_BUDGET_S, services.monotonic))
        read = _read_one(board, identifier, ids.get(identifier), company)
        if read.state in (chat.FOUND, chat.NOT_FOUND) and not read.comment_unread:
            state.keep(name, read)
        reads.append(read)
    reads += [chat.Read(identifier, chat.NOT_OURS) for identifier in other[:chat.MAX_TICKETS]]
    return reads


def _split_pair(words: str) -> Tuple[str, str]:
    """(the words made well-formed, a first half of a pair they end with, held back for the next piece; "" when there is none)."""
    if words and "\ud800" <= words[-1] <= "\udbff":
        return wellformed.text(words[:-1]), words[-1]
    return wellformed.text(words), ""


def line(value) -> bytes:
    return json.dumps(value).encode("utf-8") + b"\n"


def stop_line(sentence: str) -> bytes:
    """The answer's end when there is no answer: the page drops whatever text came and shows this one sentence."""
    return line({"t": "stop", "sentence": sentence})


class Answering:
    """The streamed answer, as the WSGI body: one JSON line per piece of text, then one last line, `done` with the answer drawn by the
    view's Markdown renderer (links and images off), or `stop` with one sentence. Its end (recording the tokens, freeing the slot,
    closing the model's stream) runs once, when the body is read to its end or when the server closes it, whichever comes first."""

    def __init__(self, pieces: Iterator[m.Piece], monotonic: Callable[[], float], render: Callable[[str, str], str],
                 finish: Callable[[str, m.Usage], None]):
        self._pieces, self._monotonic, self._render, self._finish = pieces, monotonic, render, finish
        self._lock = threading.Lock()
        self._done = False
        self._started = False
        self._lines = self._run()

    def __iter__(self):
        return self

    def __next__(self) -> bytes:
        self._started = True
        return next(self._lines)

    def _run(self) -> Iterator[bytes]:
        began = self._monotonic()
        parts: List[str] = []
        ending, usage = GONE, m.Usage()
        try:
            try:
                tail = yield from self._pieces_as_lines(began, parts)
            except Exception as error:
                # Raised while the body is read, so past the app's own handler: said as a failure, its class only in the log.
                frame = error.__traceback__
                while frame.tb_next:
                    frame = frame.tb_next
                log.error("chat: the answer failed: %s at %s:%d", type(error).__name__, frame.tb_frame.f_code.co_filename.rsplit("/", 1)[-1],
                          frame.tb_lineno)
                tail = (m.FAILED, m.Usage(), stop_line(chat.ending_sentence(m.FAILED)))
            ending, usage, last = tail
            yield last
        finally:
            self._end(ending, usage)

    def _pieces_as_lines(self, began: float, parts: List[str]):
        """Yields a line for each piece of text; returns (how it ended, the tokens, the last line). Each piece is made well-formed
        (wellformed.py) before it is sent or kept; a piece that ends with the first half of a pair holds it back for the next, so a
        character split between two pieces comes through whole."""
        ending, usage = GONE, m.Usage()
        held = ""
        for piece in self._pieces:
            late = self._monotonic() - began > chat.ANSWER_BUDGET_S
            if piece.kind == m.END:
                # An end that comes past the limit (the real side's own timer ends the call there) is still stopped, and the
                # tokens the API reported for it are still kept.
                ending, usage = STOPPED if late else piece.ending, piece.usage or m.Usage()
                break
            if late:
                ending = STOPPED
                break
            said, held = _split_pair(held + piece.text)
            parts.append(said)
            yield line({"t": "text", "v": said})
        words = "".join(parts) + wellformed.text(held)
        if ending == STOPPED:
            return ending, usage, stop_line(chat.TOO_SLOW)
        if ending in (m.ENDED, m.CUT) and words.strip():
            return ending, usage, line({"t": "done", "html": self._render(words, chat.CUT_NOTE if ending == m.CUT else "")})
        if ending in (m.ENDED, m.CUT):
            return ending, usage, stop_line(chat.NO_ANSWER)
        if ending == GONE:
            # The model's stream ended with no end piece: a fault of the real side, said as a failure.
            return m.FAILED, usage, stop_line(chat.ending_sentence(m.FAILED))
        return ending, usage, stop_line(chat.ending_sentence(ending))

    def _end(self, ending: str, usage: m.Usage) -> None:
        with self._lock:
            if self._done:
                return
            self._done = True
        try:
            close = getattr(self._pieces, "close", None)
            if close:
                close()
        finally:
            self._finish(ending, usage)

    def close(self) -> None:
        """Called by the server when the body is done or the browser went away."""
        if self._started:
            self._lines.close()          # runs the generator's end, if it has not run
        self._end(GONE, m.Usage())       # an answer never started (or already ended: then this does nothing)


def finisher(store, state: ChatState, project: str, row: int) -> Callable[[str, m.Usage], None]:
    """What runs once at an answer's end: its row gets how it ended and the tokens; its slot is given back."""
    def finish(ending: str, usage: m.Usage) -> None:
        try:
            store.chat_end(row, ending, usage)
        except sqlite3.Error as error:
            log.error("chat: the count of a message was not finished: %s", type(error).__name__)
        finally:
            state.give_back(project)
    return finish
