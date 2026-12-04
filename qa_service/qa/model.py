"""The chat's model: one interface, like the board, the git host, the app site and the webhook.

What the chat sends is decided elsewhere (chat.py). This interface carries one request out and the answer back as pieces, and
tries a key. The real side is model_http.py, the only code that talks to Anthropic; the fake is fakes/model.py. Nothing here
opens a connection, reads a clock or imports the SDK.

The fixed facts of the call are here, each in one place: the model, the one address the key is ever sent to, the effort, and
the longest answer. They are never a registration value and never taken from a request.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Optional, Tuple

from .answer import Answer

# The model the chat asks. Claude Sonnet 5.5: fast, at low effort, streamed.
MODEL_ID = "claude-sonnet-5-5"
# The one address the chat key is sent to: Anthropic's API. Fixed here, never a registration value, never from a request.
API_ADDRESS = "https://api.anthropic.com"
# Low effort: short thinking, skipped on most simple questions, so the first words come at once.
EFFORT = "low"
# The longest answer, in tokens (thinking counts toward it). Answers are asked to be short; this bounds a runaway one.
MAX_TOKENS = 1500

# How a stream ended. Exactly one END piece ends every stream, and nothing follows it.
ENDED = "ended"              # the model finished its answer
CUT = "cut"                  # the answer reached MAX_TOKENS: what came is kept, and a sentence says it was cut
REFUSED = "refused"          # the model declined (stop_reason "refusal"): anything that came is not an answer
RATE_LIMITED = "rate_limited"
OVERLOADED = "overloaded"
KEY_REFUSED = "key_refused"  # the key was refused (401, 403)
BAD_REQUEST = "bad_request"
UNREACHABLE = "unreachable"
TIMED_OUT = "timed_out"
DROPPED = "dropped"          # the connection went away in the middle of the answer
FAILED = "failed"            # any other failure of the API or the SDK
ENDINGS = (ENDED, CUT, REFUSED, RATE_LIMITED, OVERLOADED, KEY_REFUSED, BAD_REQUEST, UNREACHABLE, TIMED_OUT, DROPPED, FAILED)

TEXT, END = "text", "end"


@dataclass(frozen=True)
class Usage:
    """The tokens the API reported for one call; 0 where it reported none."""
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_write: int = 0


@dataclass(frozen=True)
class Request:
    """What the chat sends, and all of it. `system_fixed` is the fixed text; `system_board` is the project's name and the listed
    tickets (cached with it); `messages` the conversation, each {"role": "user"|"assistant", "content": str or text blocks}."""
    system_fixed: str
    system_board: str
    messages: Tuple[dict, ...]


@dataclass(frozen=True)
class Piece:
    """One piece of a streamed answer: some text, or the end with how it ended and the tokens the API reported."""
    kind: str
    text: str = ""
    ending: str = ""
    usage: Optional[Usage] = None


def text(words: str) -> Piece:
    return Piece(TEXT, text=words)


def end(ending: str, usage: Optional[Usage] = None) -> Piece:
    if ending not in ENDINGS:
        raise ValueError("not a way a stream ends: %r" % ending)
    return Piece(END, ending=ending, usage=usage or Usage())


class Model:
    def stream(self, request: Request, limit_s: float) -> Iterator[Piece]:
        """The answer as it arrives: TEXT pieces, then one END piece. Never raises for anything the API or the network does:
        that is an END piece with its ending. Nothing is retried. Closing the iterator early stops the call. Past `limit_s`
        seconds from the start the call is stopped from outside, even while a read waits, and ends as TIMED_OUT."""
        raise NotImplementedError

    def try_key(self) -> Answer[bool]:
        """One cheap call with the key, before it is kept: True when the API took it. Else one sentence (no key, no host words),
        with `status` 401 or 403 when the API answered and refused it."""
        raise NotImplementedError
