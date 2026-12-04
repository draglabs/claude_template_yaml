"""The real side of the chat's model, driven through the installed SDK with an in-memory transport: no connection is opened.

The SDK's own client is built exactly as the service builds it, and its HTTP layer is given httpx2's MockTransport, which answers
from canned server-sent events. So what is asserted is what the SDK really sends (address, headers, body) and how the real side
reads every way a stream ends. Skipped, with a reason, where the SDK is not installed: the service and every other test run without it.
"""
import json
import os
import unittest
from unittest import mock

import helpers  # noqa: F401
from qa import model as m

try:
    import anthropic  # noqa: F401
    import httpx2
except ImportError:          # pragma: no cover - the SDK is optional for the tests
    anthropic = None

KEY = "fake-chat-key-0123456789abcdef"


def sse(*events):
    """The body of a server-sent event stream: each (name, data) pair as `event:` and `data:` lines."""
    out = []
    for name, data in events:
        out.append("event: %s\ndata: %s\n\n" % (name, json.dumps(data)))
    return "".join(out).encode("utf-8")


def start(input_tokens=40, cache_read=0, cache_write=300):
    return ("message_start", {"type": "message_start", "message": {
        "id": "msg_fake", "type": "message", "role": "assistant", "model": m.MODEL_ID, "content": [], "stop_reason": None,
        "stop_sequence": None, "usage": {"input_tokens": input_tokens, "output_tokens": 1, "cache_read_input_tokens": cache_read,
                                         "cache_creation_input_tokens": cache_write}}})


def block(index=0):
    return ("content_block_start", {"type": "content_block_start", "index": index, "content_block": {"type": "text", "text": ""}})


def delta(words, index=0):
    return ("content_block_delta", {"type": "content_block_delta", "index": index, "delta": {"type": "text_delta", "text": words}})


def thinking_block(index=0):
    return ("content_block_start", {"type": "content_block_start", "index": index,
                                    "content_block": {"type": "thinking", "thinking": "", "signature": ""}})


def stop_block(index=0):
    return ("content_block_stop", {"type": "content_block_stop", "index": index})


def finish(reason, output_tokens=12):
    return [("message_delta", {"type": "message_delta", "delta": {"stop_reason": reason, "stop_sequence": None},
                               "usage": {"output_tokens": output_tokens}}),
            ("message_stop", {"type": "message_stop"})]


def request():
    return m.Request("FIXED TEXT", "BOARD TEXT", ({"role": "user", "content": "What is ACM-1?"},))


@unittest.skipIf(anthropic is None, "the Anthropic SDK is not installed here, so the real side cannot be driven")
class RealSideTest(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.answer = lambda req: httpx2.Response(200, headers={"content-type": "text/event-stream"},
                                                  content=sse(start(), block(), delta("Hello"), delta(" there."), stop_block(), *finish("end_turn")))

    def model(self):
        from qa.model_http import AnthropicModel

        def handler(req):
            self.sent.append(req)
            return self.answer(req)
        return AnthropicModel(KEY, (KEY,), transport=httpx2.MockTransport(handler))

    def run_stream(self):
        return list(self.model().stream(request(), 30))

    def body(self, index=0):
        return json.loads(self.sent[index].content.decode("utf-8"))

    # --- what is sent ---
    def test_the_call_goes_to_the_one_fixed_address_with_the_key_in_its_header_and_nowhere_else(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_BASE_URL": "https://elsewhere.example.test", "ANTHROPIC_API_KEY": "other-key-in-env-00000",
                                          "ANTHROPIC_AUTH_TOKEN": "other-token-in-env-0000"}):
            self.run_stream()
        self.assertEqual(len(self.sent), 1)
        sent = self.sent[0]
        self.assertEqual(str(sent.url), m.API_ADDRESS + "/v1/messages")
        self.assertEqual(sent.method, "POST")
        # This SDK (2.17) sends the key as a bearer token; the environment's key and token are not used.
        self.assertEqual(sent.headers["authorization"], "Bearer " + KEY)
        self.assertNotIn("x-api-key", {name.lower() for name in sent.headers})
        self.assertNotIn("in-env", repr(sent.headers))
        self.assertNotIn(KEY, str(sent.url))
        self.assertNotIn(KEY, sent.content.decode("utf-8"))

    def test_the_body_is_exactly_the_documented_shape(self):
        self.run_stream()
        body = self.body()
        self.assertEqual(sorted(body), ["max_tokens", "messages", "model", "output_config", "stream", "system"])
        self.assertEqual(body["model"], "claude-sonnet-5-5")
        self.assertEqual(body["max_tokens"], m.MAX_TOKENS)
        self.assertEqual(body["output_config"], {"effort": "low"})
        self.assertIs(body["stream"], True)
        self.assertEqual(body["system"], [{"type": "text", "text": "FIXED TEXT"},
                                          {"type": "text", "text": "BOARD TEXT", "cache_control": {"type": "ephemeral"}}])
        self.assertEqual(body["messages"], [{"role": "user", "content": "What is ACM-1?"}])
        for refused in ("thinking", "temperature", "top_p", "top_k", "tools", "tool_choice", "metadata", "fallbacks", "speed"):
            self.assertNotIn(refused, body)

    def test_nothing_is_retried(self):
        self.answer = lambda req: httpx2.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}})
        pieces = self.run_stream()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(pieces[-1].ending, m.OVERLOADED)

    def test_a_redirect_is_not_followed(self):
        self.answer = lambda req: httpx2.Response(307, headers={"location": "https://elsewhere.example.test/v1/messages"})
        pieces = self.run_stream()
        self.assertEqual([str(one.url) for one in self.sent], [m.API_ADDRESS + "/v1/messages"])
        self.assertEqual(pieces[-1].kind, m.END)
        self.assertNotEqual(pieces[-1].ending, m.ENDED)

    # --- how it ends ---
    def test_a_normal_answer_streams_its_text_then_ends_with_the_reported_tokens(self):
        pieces = self.run_stream()
        self.assertEqual([one.text for one in pieces if one.kind == m.TEXT], ["Hello", " there."])
        self.assertEqual(pieces[-1], m.end(m.ENDED, m.Usage(input_tokens=40, output_tokens=12, cache_read=0, cache_write=300)))

    def test_thinking_blocks_are_not_text(self):
        self.answer = lambda req: httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=sse(
            start(), thinking_block(0), stop_block(0), block(1), delta("Answer.", 1), stop_block(1), *finish("end_turn")))
        pieces = self.run_stream()
        self.assertEqual([one.text for one in pieces if one.kind == m.TEXT], ["Answer."])

    def test_an_answer_at_its_length_limit_is_cut(self):
        self.answer = lambda req: httpx2.Response(200, headers={"content-type": "text/event-stream"},
                                                  content=sse(start(), block(), delta("Long"), stop_block(), *finish("max_tokens")))
        self.assertEqual(self.run_stream()[-1].ending, m.CUT)

    def test_a_refusal_before_any_text(self):
        self.answer = lambda req: httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=sse(start(), *finish("refusal", 0)))
        pieces = self.run_stream()
        self.assertEqual([one.kind for one in pieces], [m.END])
        self.assertEqual(pieces[-1].ending, m.REFUSED)

    def test_a_refusal_in_the_middle_of_the_answer(self):
        self.answer = lambda req: httpx2.Response(200, headers={"content-type": "text/event-stream"},
                                                  content=sse(start(), block(), delta("Part of"), stop_block(), *finish("refusal")))
        pieces = self.run_stream()
        self.assertEqual(pieces[-1].ending, m.REFUSED)

    def test_an_error_event_in_the_middle_of_the_stream(self):
        self.answer = lambda req: httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=sse(
            start(), block(), delta("Part"), ("error", {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded " + KEY}})))
        pieces = self.run_stream()
        self.assertEqual(pieces[-1].ending, m.OVERLOADED)
        self.assertEqual(pieces[-1].usage.input_tokens, 40)

    def test_each_refusal_of_the_api_is_its_own_ending(self):
        for status, kind, ending in ((401, "authentication_error", m.KEY_REFUSED), (403, "permission_error", m.KEY_REFUSED),
                                     (429, "rate_limit_error", m.RATE_LIMITED), (400, "invalid_request_error", m.BAD_REQUEST),
                                     (500, "api_error", m.FAILED), (529, "overloaded_error", m.OVERLOADED)):
            with self.subTest(status=status):
                self.answer = lambda req, s=status, k=kind: httpx2.Response(s, json={"type": "error", "error": {"type": k, "message": "no " + KEY}})
                self.assertEqual(self.run_stream()[-1].ending, ending)

    def test_a_connection_that_drops_in_the_middle(self):
        def dropping(req):
            def body():
                yield sse(start(), block(), delta("Part"))
                raise httpx2.RemoteProtocolError("peer closed connection")
            return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=body())
        self.answer = dropping
        pieces = self.run_stream()
        self.assertEqual(pieces[-1].ending, m.DROPPED)

    def test_no_connection_and_a_timeout(self):
        for error, ending in ((httpx2.ConnectError("refused"), m.UNREACHABLE), (httpx2.ReadTimeout("slow"), m.TIMED_OUT)):
            with self.subTest(ending=ending):
                def failing(req, e=error):
                    raise e
                self.answer = failing
                self.assertEqual(self.run_stream()[-1].ending, ending)

    def test_closing_early_stops_the_call(self):
        stream = self.model().stream(request(), 30)
        self.assertEqual(next(stream).text, "Hello")
        stream.close()           # the browser went away: nothing more is read, and nothing raises

    def test_past_its_time_limit_the_call_is_stopped_from_outside_and_ends_timed_out(self):
        import time

        def slow(req):
            def body():
                yield sse(start(), block())
                for n in range(50):
                    time.sleep(0.02)
                    yield sse(delta("w%d " % n))
                yield sse(stop_block(), *finish("end_turn"))
            return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=body())
        self.answer = slow
        began = time.monotonic()
        pieces = list(self.model().stream(request(), 0.15))
        self.assertLess(time.monotonic() - began, 0.8)
        self.assertEqual(pieces[-1].ending, m.TIMED_OUT)
        self.assertLess(len(pieces), 50)

    # --- the try of a key ---
    def test_the_try_is_one_free_token_count_at_the_fixed_address(self):
        self.answer = lambda req: httpx2.Response(200, json={"input_tokens": 3})
        answer = self.model().try_key()
        self.assertTrue(answer.ok)
        self.assertEqual(str(self.sent[0].url), m.API_ADDRESS + "/v1/messages/count_tokens")
        self.assertEqual(self.sent[0].headers["authorization"], "Bearer " + KEY)
        self.assertEqual(self.body()["model"], m.MODEL_ID)

    def test_a_refused_key_and_no_answer_are_two_sentences_with_no_host_words(self):
        self.answer = lambda req: httpx2.Response(401, json={"type": "error", "error": {"type": "authentication_error", "message": "bad " + KEY}})
        refused = self.model().try_key()
        self.assertFalse(refused.ok)
        self.assertEqual(refused.status, 401)

        def failing(req):
            raise httpx2.ConnectError("refused " + KEY)
        self.answer = failing
        silent = self.model().try_key()
        self.assertFalse(silent.ok)
        self.assertEqual(silent.status, 0)
        for answer in (refused, silent):
            self.assertNotIn(KEY, answer.problem)
            self.assertNotIn("bad", answer.problem)


class ParamsWithoutTheSdkTest(unittest.TestCase):
    """The body is built without the SDK, so the shape is checked even where the SDK is absent."""

    def test_params(self):
        from qa.model_http import params_for
        params = params_for(request())
        self.assertEqual(params["model"], m.MODEL_ID)
        self.assertEqual(params["output_config"], {"effort": m.EFFORT})
        self.assertNotIn("thinking", params)
        self.assertNotIn("tools", params)


if __name__ == "__main__":
    unittest.main()
