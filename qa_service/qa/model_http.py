"""The real model: Anthropic's official Python SDK, and the only code in the service that talks to Anthropic.

The SDK is imported here, inside the calls, and nowhere else: the service starts, and every test runs, without it.

The client is built for each call, explicitly, so nothing about where the key goes is left to the environment:
- `api_key` is the project's own key, given as an argument, so the SDK reads no credential from the environment or a profile;
- `base_url` is model.API_ADDRESS, given as an argument, so `ANTHROPIC_BASE_URL` is never consulted;
- `max_retries=0`: nothing is retried without the person (a timeout included);
- the HTTP client follows no redirect (the SDK's default client does, and the key's header would go with it: this SDK sends it
  as `Authorization: Bearer`) and reads no proxy or netrc setting from the environment (`trust_env=False`);
- a timer stops the call from outside at its time limit, even while a read waits (the SDK drops the API's keep-alive pings, so
  during a long think nothing else would reach a check);
- the SDK's and httpx2's loggers are held at WARNING, so no request line or body (message text) reaches the log, whatever
  `ANTHROPIC_LOG` says.
No exception's text is ever used: an error becomes one of model.ENDINGS by its type, and a log line names only its class.
"""
from __future__ import annotations

import logging
import threading
from typing import Any, Dict, Iterator, Optional, Sequence

from . import model as m
from .answer import Answer

log = logging.getLogger("qa")

CONNECT_TIMEOUT_S = 5.0
READ_TIMEOUT_S = 20.0           # the longest wait for the next piece of an answer; the whole answer is bounded by the chat
WRITE_TIMEOUT_S = 10.0
POOL_TIMEOUT_S = 5.0
TRY_TIMEOUT_S = 10.0
SDK_LOGGERS = ("anthropic", "httpx2", "httpcore2")
# What a key try sends: one word, counted and not answered. Counting tokens is free (Anthropic's token-counting page).
TRY_MESSAGE = "ping"

KEY_TRY_REFUSED = "Anthropic refused the key."
KEY_TRY_SILENT = "Anthropic did not answer."


def params_for(request: m.Request) -> Dict[str, Any]:
    """The whole body of the call, built from the request and the fixed facts in model.py, and nothing else. No `thinking` (on
    this model `disabled` is refused, and left out it is adaptive, which low effort keeps short), no tools, no sampling settings."""
    return {
        "model": m.MODEL_ID,
        "max_tokens": m.MAX_TOKENS,
        "system": [{"type": "text", "text": request.system_fixed},
                   {"type": "text", "text": request.system_board, "cache_control": {"type": "ephemeral"}}],
        "messages": [dict(one) for one in request.messages],
        "output_config": {"effort": m.EFFORT},
    }


def _usage(found: Any, before: m.Usage) -> m.Usage:
    """The counts an SDK usage object carries, over what was known before; a count it does not carry stays as it was."""
    def count(name: str, old: int) -> int:
        value = getattr(found, name, None)
        return value if isinstance(value, int) and not isinstance(value, bool) else old
    return m.Usage(input_tokens=count("input_tokens", before.input_tokens), output_tokens=count("output_tokens", before.output_tokens),
                   cache_read=count("cache_read_input_tokens", before.cache_read),
                   cache_write=count("cache_creation_input_tokens", before.cache_write))


def _error_kind(error: Any) -> str:
    """The error type the API named in its body, if any ("overloaded_error"); never its message."""
    body = getattr(error, "body", None)
    inner = body.get("error") if isinstance(body, dict) else None
    kind = inner.get("type") if isinstance(inner, dict) else None
    return kind if isinstance(kind, str) else ""


class AnthropicModel(m.Model):
    def __init__(self, key: str, secrets: Sequence[str], transport: Any = None):
        """`key` is the project's chat key. `transport` is for a test only: an httpx2 transport that answers in memory."""
        self._key = key
        self._secrets = tuple(secrets)
        self._transport = transport

    def __repr__(self) -> str:
        return "<AnthropicModel: key not shown>"

    def _client(self, anthropic: Any, read_timeout_s: float):
        for name in SDK_LOGGERS:
            logging.getLogger(name).setLevel(logging.WARNING)
        extra = {"transport": self._transport} if self._transport is not None else {}
        http = anthropic.DefaultHttpxClient(follow_redirects=False, trust_env=False, **extra)
        timeout = anthropic.Timeout(read_timeout_s, connect=CONNECT_TIMEOUT_S, read=read_timeout_s, write=WRITE_TIMEOUT_S, pool=POOL_TIMEOUT_S)
        return anthropic.Anthropic(api_key=self._key, base_url=m.API_ADDRESS, max_retries=0, timeout=timeout, http_client=http)

    def _ending(self, anthropic: Any, httpx2: Any, error: BaseException, started: bool) -> str:
        if isinstance(error, (anthropic.APITimeoutError, httpx2.TimeoutException)):
            return m.TIMED_OUT
        if isinstance(error, anthropic.APIConnectionError) or isinstance(error, httpx2.TransportError):
            return m.DROPPED if started else m.UNREACHABLE
        if isinstance(error, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
            return m.KEY_REFUSED
        if isinstance(error, anthropic.RateLimitError):
            return m.RATE_LIMITED
        if isinstance(error, anthropic.BadRequestError):
            return m.BAD_REQUEST
        if isinstance(error, anthropic.APIStatusError):
            kind = _error_kind(error)
            if isinstance(error, getattr(anthropic, "OverloadedError", ())) or kind == "overloaded_error" or getattr(error, "status_code", 0) == 529:
                return m.OVERLOADED
            if kind == "rate_limit_error":
                return m.RATE_LIMITED
            if kind in ("authentication_error", "permission_error"):
                return m.KEY_REFUSED
        return m.FAILED

    def stream(self, request: m.Request, limit_s: float) -> Iterator[m.Piece]:
        try:
            import anthropic
            import httpx2
        except ImportError:
            log.error("chat: the Anthropic SDK is not installed, so the model cannot be asked")
            yield m.end(m.FAILED)
            return
        usage, started, client = m.Usage(), False, None
        expired, opened = threading.Event(), []

        def stop() -> None:
            expired.set()
            for one in opened:
                try:
                    one.close()        # unblocks a read that is waiting; the loop then ends as TIMED_OUT
                except Exception:
                    pass
        timer = threading.Timer(limit_s, stop)
        timer.daemon = True
        try:
            client = self._client(anthropic, READ_TIMEOUT_S)
            timer.start()
            with client.messages.stream(**params_for(request)) as stream:
                opened.append(stream)
                for event in stream:
                    if expired.is_set():
                        break
                    kind = getattr(event, "type", "")
                    if kind == "message_start":
                        usage = _usage(getattr(event.message, "usage", None), usage)
                    elif kind == "message_delta":
                        usage = _usage(getattr(event, "usage", None), usage)
                    elif kind == "content_block_delta" and getattr(event.delta, "type", "") == "text_delta":
                        started = True
                        yield m.text(event.delta.text)
                if expired.is_set():
                    raise TimeoutError("the answer's time limit")
                final = stream.get_final_message()
            usage = _usage(getattr(final, "usage", None), usage)
            # The stop reason is read before anything is called an answer: a refusal is never one, whatever text came before it.
            reason = getattr(final, "stop_reason", None)
            ending = m.REFUSED if reason == "refusal" else m.CUT if reason == "max_tokens" else m.ENDED
        except GeneratorExit:
            raise
        except Exception as error:      # every failure of the API, the network or the SDK: its class, never its text
            ending = m.TIMED_OUT if expired.is_set() else self._ending(anthropic, httpx2, error, started)
            log.warning("chat: the model's call ended as %s (%s)", ending, type(error).__name__)
        finally:
            timer.cancel()
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass
        yield m.end(ending, usage)

    def try_key(self) -> Answer[bool]:
        try:
            import anthropic
        except ImportError:
            log.error("chat: the Anthropic SDK is not installed, so the key cannot be tried")
            return Answer(problem=KEY_TRY_SILENT)
        client: Optional[Any] = None
        try:
            client = self._client(anthropic, TRY_TIMEOUT_S)
            client.messages.count_tokens(model=m.MODEL_ID, messages=[{"role": "user", "content": TRY_MESSAGE}])
            return Answer(value=True)
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as error:
            return Answer(problem=KEY_TRY_REFUSED, status=getattr(error, "status_code", 401))
        except Exception as error:
            log.warning("chat: the key try did not get an answer (%s)", type(error).__name__)
            return Answer(problem=KEY_TRY_SILENT)
        finally:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass
