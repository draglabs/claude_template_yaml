"""The board chat (W-H5) through the WSGI app, as a signed-in person uses it, with the fake model: the switch off and on, the key,
the bubble, a streamed answer, exactly what the model is sent, every way an answer ends, the limits, and what is kept and logged."""
import json
import os
import re
import sqlite3

import helpers  # noqa: F401  (puts the service on the path)
import switch_help
from chat_case import ALPHA, CHAT_KEY, MARKER, ChatCase, comment, row
from qa import chat, chat_flow, model as m

ORIGIN = "https://dev.alpha.example.test"


class SwitchedOffTest(ChatCase):
    def test_off_the_chat_paths_answer_exactly_as_an_unknown_path(self):
        for path, like in (("/chat", "/nothing-here"), ("/chat.js", "/nothing-here"), ("/settings/chat-ceiling", "/settings/nothing-here")):
            unknown_get = self.client.get(like, ALPHA)
            unknown_post = self.client.post(like, ALPHA, {"csrf_token": "wrong"}, origin="https://evil.example.test")
            with self.subTest(path=path):
                got = self.client.get(path, ALPHA)
                self.assertEqual((got.status, got.headers, got.body), (unknown_get.status, unknown_get.headers, unknown_get.body))
                posted = self.client.post(path, ALPHA, {"csrf_token": "wrong"}, origin="https://evil.example.test")
                self.assertEqual((posted.status, posted.body), (unknown_post.status, unknown_post.body))
                no_token = self.client.post(path, ALPHA, {"conversation": "[]"})
                self.assertEqual(no_token.status, 404)
        self.assertEqual(self.model.requests, [])

    def test_off_with_a_key_set_by_hand_the_view_draws_nothing_of_the_chat(self):
        # a key in the file but the switch off: the view is as it was
        self.switch_on()
        self.set_key()
        self.switch_on(False)
        for path in ("/", "/?frame=1", "/?tab=planning"):
            text = self.client.get(path, ALPHA).text
            for needle in ("qa-chat", "/chat.js", "Ask about the board"):
                self.assertNotIn(needle, text, path)

    def test_off_the_settings_page_has_no_chat_section_and_refuses_the_key_as_an_unknown_kind(self):
        text = self.client.get("/settings", ALPHA).text
        self.assertNotIn("The board chat</h2>", text)
        self.assertNotIn("chat_key", text)
        refused = self.set_key()
        self.assertEqual(refused.status, 400)
        self.assertIn("That is not a kind of secret this page sets.", refused.text)
        self.assertEqual(self.files()[1].get("qa_chatbot_api_key_anthropic"), None)
        self.assertEqual(self.model.key_tries, 0)


class BothStatesTest(ChatCase):
    def test_the_view_draws_the_chat_only_with_the_switch_on_and_a_key(self):
        self.switch_on()
        self.set_key()
        self.switch_on(False)

        def check(on):
            for path in ("/", "/?frame=1", "/?tab=p-p1", "/?tab=planning"):
                text = self.client.get(path, ALPHA).text
                self.assertEqual("data-qa-chat" in text, on, path)
                self.assertEqual('<script src="/chat.js" defer></script>' in text, on, path)
            self.assertEqual(self.client.get("/chat.js", ALPHA).status, 200 if on else 404)
        switch_help.each_state(self, self.project(), chat.SWITCH, check)

    def test_the_panel_says_what_is_sent_for_a_named_ticket(self):
        self.switch_on()
        self.set_key()
        text = self.client.get("/", ALPHA).text
        note = re.sub(r"\s+", " ", re.search(r'<p class="qa-chat-note">.*?</p>', text, re.S).group(0))
        for words in ("title", "description", "newest comment", "an agent or a person", "when", "sent to Anthropic"):
            self.assertIn(words, note)
        self.assertNotIn("last comment", note)


class NoKeyTest(ChatCase):
    def test_on_without_a_key_there_is_no_bubble_and_the_chat_says_so_in_one_sentence(self):
        self.switch_on()
        self.assertNotIn("data-qa-chat", self.client.get("/", ALPHA).text)
        status, lines, _, _ = self.ask("hello")
        self.assertEqual(status, 400)
        self.assertEqual(lines, [{"t": "stop", "sentence": chat.NO_KEY}])
        self.assertEqual(self.model.requests, [])


class KeyOnTheSettingsPageTest(ChatCase):
    def test_the_key_is_tried_kept_recorded_by_name_and_never_shown(self):
        self.switch_on()
        page = self.client.get("/settings", ALPHA).text
        self.assertIn("The board chat</h2>", page)
        note = re.sub(r"\s+", " ", re.search(r'<p class="note">When a signed-in person asks the chat.*?</p>', page, re.S).group(0))
        # What a named ticket gives the chat, as chat.build_request sends it: its title, its description, its newest comment, who wrote it
        for words in ("title", "description", "newest comment", "an agent or a person", "when"):
            self.assertIn(words, note)
        response = self.set_key()
        self.assertEqual(response.status, 200)
        self.assertEqual(self.model.key_tries, 1)
        self.assertEqual(self.files()[1]["qa_chatbot_api_key_anthropic"], CHAT_KEY)
        self.assertEqual(self.project().secrets.chat_key, CHAT_KEY)
        self.assertNotIn(CHAT_KEY, response.text)
        self.assertNotIn(CHAT_KEY, self.client.get("/settings", ALPHA).text)
        self.assertEqual(self.store().load_changes(1)[0].what, "chat key")
        self.assertNotIn(CHAT_KEY, repr(self.store().load_changes(10)))

    def test_a_key_anthropic_refuses_is_not_kept(self):
        from qa.answer import Answer
        self.switch_on()
        for answer, words in ((Answer(problem="x", status=401), "Anthropic answered, but refused the key"),
                              (Answer(problem="x"), "Anthropic did not answer")):
            with self.subTest(words=words):
                self.model.key_answer = answer
                response = self.set_key()
                self.assertEqual(response.status, 400)
                self.assertIn(words, response.text)
                self.assertIn("Nothing was changed.", response.text)
                self.assertNotIn("qa_chatbot_api_key_anthropic", self.files()[1])

    def test_only_a_presser_sets_it_and_the_ceiling(self):
        self.switch_on()
        self.sign_in_bob()
        self.assertEqual(self.set_key().status, 403)
        self.assertEqual(self.act("chat-ceiling", {"ceiling": "5"}).status, 403)
        self.assertNotIn("qa_chatbot_api_key_anthropic", self.files()[1])
        self.assertIsNone(self.store().chat_ceiling())

    def test_the_ceiling_is_shown_set_and_recorded(self):
        self.switch_on()
        self.assertIn('value="%d"' % chat.DAILY_CEILING_DEFAULT, self.client.get("/settings", ALPHA).text)
        response = self.act("chat-ceiling", {"ceiling": "35"})
        self.assertEqual(response.status, 200)
        self.assertIn("The daily ceiling of the chat is now 35 messages.", response.text)
        self.assertEqual(self.store().chat_ceiling(), 35)
        self.assertEqual(self.store().load_changes(1)[0].what, "chat daily ceiling: 35 messages")
        bad = self.act("chat-ceiling", {"ceiling": "lots"})
        self.assertEqual(bad.status, 400)
        self.assertEqual(self.store().chat_ceiling(), 35)

class AnswerTest(ChatCase):
    def setUp(self):
        super().setUp()
        self.ready()

    def test_the_view_on_every_tab_and_in_the_window_draws_the_bubble_once(self):
        for path in ("/", "/?frame=1", "/?tab=planning", "/?frame=1&tab=p-p1"):
            text = self.client.get(path, ALPHA).text
            self.assertEqual(text.count("data-qa-chat "), 1, path)
            self.assertIn('aria-controls="qa-chat-panel"', text)
            self.assertIn('role="log" aria-live="polite"', text)
            self.assertIn('<label for="qa-chat-text">', text)

    def test_one_post_is_answered_as_a_stream_read_as_it_comes(self):
        status, headers, body = self.call([{"role": "user", "content": "what is ACM-1 about?"}])
        self.assertEqual(status, 200)
        self.assertEqual(self.header(headers, "Content-Type"), "application/x-ndjson; charset=utf-8")
        self.assertIsNone(self.header(headers, "Content-Length"))
        self.assertEqual(len([v for k, v in headers if k.lower() == "content-security-policy"]), 1)
        first = json.loads(next(body))
        self.assertEqual(first, {"t": "text", "v": "An answer, "})
        self.assertEqual(self.app.chat.open_count("alpha"), 1)          # the slot is held while the answer streams
        second = json.loads(next(body))
        self.assertEqual(second["v"], "in **two** pieces.")
        last = json.loads(next(body))
        self.assertEqual(last["t"], "done")
        self.assertIn("<strong>two</strong>", last["html"])
        with self.assertRaises(StopIteration):
            next(body)
        body.close()
        self.assertEqual(self.app.chat.open_count(), 0)

    def test_the_request_holds_the_whitelist_and_nothing_else_of_the_board(self):
        self.board.comments_by_issue["id-1"].append(comment("an older comment SHOULD-NOT-GO", "2026-11-01T09:00:00Z"))
        status, lines, _, _ = self.ask("I am looking at acm-1. What is drizzle?")
        self.assertEqual(status, 200)
        request = self.model.requests[-1]
        self.assertEqual(request.system_fixed, chat.SYSTEM_FIXED)
        board = request.system_board
        self.assertIn("The project: alpha", board)
        for words in ('"identifier": "ACM-1"', '"title": "Ticket 1"', '"board_project": "App"', '"waits_for": "First look"',
                      '"identifier": "ACM-2"', '"waits_for": "Final accept"'):
            self.assertIn(words, board)
        material = request.messages[-1]["content"][0]["text"]
        rows = [json.loads(one) for one in material.splitlines() if one.startswith("{")]
        self.assertEqual(rows, [{"identifier": "ACM-1", "state": "found on this project's board", "title": "Ticket 1",
                                 "description": "**What:** ticket 1 does a thing.",
                                 "newest_comment": {"by": "an agent", "at": "2026-12-01T11:00:00Z", "text": "the newest word on one"}}])
        self.assertEqual(request.messages[-1]["content"][1]["text"], "I am looking at acm-1. What is drizzle?")
        everything = json.dumps([request.system_fixed, request.system_board, list(request.messages)])
        for never in ("SHOULD-NOT-GO", "open the page", "agent-builder-77", "label-1", "fdr_qa", "board.example.test", "https://",
                      "id-1", "p1", helpers_secret("board_key"), CHAT_KEY, "Ticket 40", "alice", "sam"):
            self.assertNotIn(never, everything, never)
        # what the board was asked: the one ticket and its comments, with no other read
        self.assertEqual(self.board.calls[-2:], [("issue", ("id-1",)), ("comments", ("id-1", chat.COMMENTS_READ))])

    def test_a_ticket_not_in_the_list_is_read_by_its_identifier_and_must_be_that_ticket(self):
        self.board.issues["ACM-40"] = self.board.issues["id-40"]
        self.ask("and ACM-40?")
        rows = [json.loads(one) for one in self.model.requests[-1].messages[-1]["content"][0]["text"].splitlines() if one.startswith("{")]
        self.assertEqual(rows[0]["state"], "found on this project's board")
        self.assertEqual(rows[0]["title"], "Not waiting")
        # an answer that is another ticket, or another company's, is not found
        self.board.issues["ACM-41"] = dict(row(7), identifier="ACM-7")
        self.board.issues["ACM-42"] = dict(row(42), companyId="another-company")
        self.ask("ACM-41 and ACM-42")
        rows = [json.loads(one) for one in self.model.requests[-1].messages[-1]["content"][0]["text"].splitlines() if one.startswith("{")]
        self.assertEqual([one["state"] for one in rows], [chat.STATE_WORDS[chat.NOT_FOUND]] * 2)

    def test_a_ticket_not_on_the_board_unreadable_or_of_another_prefix_is_said_so(self):
        self.board.problems["comments"] = "the board did not answer"
        self.ask("ACM-99, BET-3 and ACM-2")
        rows = [json.loads(one) for one in self.model.requests[-1].messages[-1]["content"][0]["text"].splitlines() if one.startswith("{")]
        self.assertEqual([(one["identifier"], one["state"]) for one in rows],
                         [("ACM-99", chat.STATE_WORDS[chat.NOT_FOUND]), ("ACM-2", "found on this project's board"),
                          ("BET-3", chat.STATE_WORDS[chat.NOT_OURS])])
        self.assertEqual(rows[1]["newest_comment"], "(its comments could not be read just now)")
        self.assertNotIn(("issue", ("BET-3",)), self.board.calls)
        del self.board.problems["comments"]
        self.board.problems["issue"] = "the board did not answer"
        self.ask("ACM-55")
        rows = [json.loads(one) for one in self.model.requests[-1].messages[-1]["content"][0]["text"].splitlines() if one.startswith("{")]
        self.assertEqual(rows[0]["state"], chat.STATE_WORDS[chat.UNREADABLE])

    def test_the_tickets_pulled_into_one_conversation_are_bounded_and_kept_briefly(self):
        self.ask("ACM-1 ACM-2 ACM-40 ACM-41")
        rows = [json.loads(one) for one in self.model.requests[-1].messages[-1]["content"][0]["text"].splitlines() if one.startswith("{")]
        self.assertEqual(rows[-1], {"identifier": "ACM-41", "state": chat.STATE_WORDS[chat.OVER_LIMIT]})
        reads = len([c for c in self.board.calls if c[0] == "issue"])
        self.assertEqual(reads, chat.MAX_TICKETS)
        self.clock.forward(chat.TICKET_CACHE_S - 1)
        self.ask("ACM-1 again", "ok", "and ACM-2")
        self.assertEqual(len([c for c in self.board.calls if c[0] == "issue"]), reads)        # kept: no new read
        self.clock.forward(2)
        self.ask("ACM-1 again")
        self.assertEqual(len([c for c in self.board.calls if c[0] == "issue"]), reads + 1)

    def test_a_refusal_is_one_sentence_and_nothing_partial_is_left_as_an_answer(self):
        self.model.ending = m.REFUSED
        status, lines, _, _ = self.ask("ACM-1?")
        self.assertEqual(lines[-1], {"t": "stop", "sentence": "The model declined to answer that."})
        self.assertFalse(any(one["t"] == "done" for one in lines))
        self.assertEqual(self.store().chat_rows(1)[0].ending, m.REFUSED)

    def test_each_error_is_one_sentence_and_nothing_is_retried(self):
        for ending in (m.RATE_LIMITED, m.OVERLOADED, m.KEY_REFUSED, m.BAD_REQUEST, m.UNREACHABLE, m.TIMED_OUT, m.DROPPED, m.FAILED):
            with self.subTest(ending=ending):
                self.clock.forward(chat.RATE_WINDOW_S)
                before = len(self.model.requests)
                self.model.ending = ending
                _, lines, _, _ = self.ask("hello")
                self.assertEqual(lines[-1], {"t": "stop", "sentence": chat.ENDING_SENTENCES[ending]})
                self.assertEqual(len(self.model.requests), before + 1)

    def test_a_cut_answer_keeps_what_came_with_a_sentence(self):
        self.model.ending = m.CUT
        _, lines, _, _ = self.ask("long please")
        self.assertEqual(lines[-1]["t"], "done")
        self.assertIn(chat.CUT_NOTE, lines[-1]["html"])

    def test_the_answer_is_drawn_without_links_images_or_markup(self):
        self.model.chunks = ["See [the docs](https://evil.example.test/x) and ![i](https://evil.example.test/i.png) ",
                             "<script>alert(1)</script> https://evil.example.test/bare ACM-1"]
        _, lines, _, _ = self.ask("links?")
        html = lines[-1]["html"]
        for never in ("<a ", "<img", "<script", "href="):
            self.assertNotIn(never, html)
        self.assertIn("&lt;script&gt;", html)

    def test_an_answer_too_slow_is_stopped(self):
        self.model.before_each = lambda index: self.clock.forward(chat.ANSWER_BUDGET_S + 1) if index == 1 else None
        _, lines, _, _ = self.ask("slow")
        self.assertEqual(lines[-1], {"t": "stop", "sentence": chat.TOO_SLOW})
        self.assertEqual(self.model.closed, 1)
        self.assertEqual(self.store().chat_rows(1)[0].ending, chat_flow.STOPPED)
        self.assertEqual(self.model.limits[-1], chat.ANSWER_BUDGET_S)          # the model's own side is given the same limit

    def test_an_answer_ended_past_the_limit_is_stopped_and_its_reported_tokens_are_kept(self):
        # the real side's timer ends the call at the limit: its end piece, with the tokens the API reported, comes just past it
        self.model.ending = m.TIMED_OUT
        self.model.before_each = lambda index: self.clock.forward(chat.ANSWER_BUDGET_S + 1) if index == len(self.model.chunks) else None
        _, lines, _, _ = self.ask("slow")
        self.assertEqual(lines[-1], {"t": "stop", "sentence": chat.TOO_SLOW})
        kept = self.store().chat_rows(1)[0]
        self.assertEqual((kept.ending, kept.input_tokens, kept.output_tokens), (chat_flow.STOPPED, 120, 30))
        self.assertEqual(self.app.chat.open_count(), 0)

    def test_a_fault_while_the_answer_streams_is_one_sentence_and_its_class_only_in_the_log(self):
        from unittest import mock
        with mock.patch("qa.handlers.chat._render", side_effect=RuntimeError("secret words " + MARKER)):
            _, lines, _, _ = self.ask("hi")
        self.assertEqual(lines[-1], {"t": "stop", "sentence": chat.ENDING_SENTENCES[m.FAILED]})
        self.assertEqual(self.store().chat_rows(1)[0].ending, m.FAILED)
        self.assertEqual(self.app.chat.open_count(), 0)
        self.assertTrue(any("RuntimeError" in one for one in self.log.lines))
        self.assertNotIn(MARKER, "\n".join(self.log.lines))

    def test_when_the_browser_goes_away_the_model_is_closed_and_the_slot_freed(self):
        status, headers, body = self.call([{"role": "user", "content": "hi"}])
        next(body)
        body.close()
        self.assertEqual(self.model.closed, 1)
        self.assertEqual(self.app.chat.open_count(), 0)
        self.assertEqual(self.store().chat_rows(1)[0].ending, chat_flow.GONE)
        # an answer closed before it was read at all frees its slot too
        self.clock.forward(chat.RATE_WINDOW_S)
        status, headers, body = self.call([{"role": "user", "content": "hi"}])
        body.close()
        self.assertEqual(self.app.chat.open_count(), 0)

    def test_open_answers_are_bounded_and_over_the_bound_is_one_sentence_and_no_call(self):
        held = []
        for n in range(chat_flow.MAX_OPEN_PER_PROJECT):
            status, headers, body = self.call([{"role": "user", "content": "q%d" % n}])
            held.append(body)
        before = len(self.model.requests)
        status, lines, _, _ = self.ask("one more")
        self.assertEqual((status, lines), (429, [{"t": "stop", "sentence": chat.BUSY}]))
        self.assertEqual(len(self.model.requests), before)
        for body in held:
            body.close()
        self.assertLessEqual(chat_flow.MAX_OPEN_TOTAL, chat_flow.THREADS // 2)

    def test_the_rate_the_ceiling_and_the_lengths_each_say_one_sentence_and_call_nothing(self):
        for _ in range(chat.RATE_MESSAGES):
            self.ask("q")
        calls = len(self.model.requests)
        self.assertEqual(self.ask("q")[:2], (429, [{"t": "stop", "sentence": chat.RATE}]))
        self.clock.forward(chat.RATE_WINDOW_S + 1)
        self.store().set_chat_ceiling(chat.RATE_MESSAGES + 1, (self.clock(), "alice", "chat daily ceiling: test"))
        self.ask("q")
        self.clock.forward(chat.RATE_WINDOW_S + 1)
        self.assertEqual(self.ask("q")[:2], (429, [{"t": "stop", "sentence": chat.CEILING % (chat.RATE_MESSAGES + 1)}]))
        self.assertEqual(self.ask("x" * (chat.MAX_MESSAGE_CHARS + 1))[:2], (400, [{"t": "stop", "sentence": chat.TOO_LONG}]))
        many = ["q", "a"] * (chat.MAX_TURNS // 2) + ["q"]
        self.assertEqual(self.ask(*many)[:2], (400, [{"t": "stop", "sentence": chat.TOO_MANY_TURNS}]))
        self.assertEqual(self.ask("q", "a")[:2], (400, [{"t": "stop", "sentence": chat.NOT_A_CONVERSATION}]))
        self.assertEqual(len(self.model.requests), calls + 1)

    def test_any_signed_in_user_may_ask_and_the_post_gate_holds(self):
        self.sign_in_bob()
        self.assertEqual(self.ask("hi")[0], 200)
        before = len(self.model.requests)
        self.assertEqual(self.ask("hi", csrf="wrong")[0], 403)
        self.assertEqual(self.ask("hi", origin="https://evil.example.test")[0], 403)
        self.assertEqual(self.ask("hi", origin=ORIGIN)[0], 403)
        self.assertEqual(self.ask("hi", user_cookie=False, csrf="x")[0], 403)
        self.assertEqual(self.client.get("/chat", ALPHA).status, 405)          # GET never calls the model
        self.assertEqual(len(self.model.requests), before)

    def test_what_is_kept_is_who_when_and_tokens_and_no_text_is_kept_or_logged(self):
        self.board.issues["id-1"]["description"] = "the description " + MARKER
        self.board.comments_by_issue["id-1"].append(comment("comment " + MARKER, "2026-12-02T09:00:00Z", authorType="agent"))
        self.model.chunks = ["answer " + MARKER]
        self.ask("question %s about ACM-1" % MARKER, "an earlier answer " + MARKER, "more " + MARKER)
        self.model.ending = m.REFUSED
        self.clock.forward(1)
        self.ask("again " + MARKER)
        rows = self.store().chat_rows(10)
        self.assertEqual([(one.username, one.ending, one.input_tokens, one.output_tokens) for one in rows],
                         [("alice", m.REFUSED, 120, 30), ("alice", m.ENDED, 120, 30)])
        self.assertIn("MARKER", "".join(self.model.requests[0].messages[-1]["content"][0]["text"]))      # it went to the model ...
        conn = sqlite3.connect(os.path.join(self.data, "alpha.sqlite3"))
        try:
            tables = [one[0] for one in conn.execute("select name from sqlite_master where type = 'table'")]
            stored = repr({t: conn.execute('select * from "%s"' % t).fetchall() for t in tables if t != "board_list"})
        finally:
            conn.close()
        self.assertNotIn(MARKER, stored)                                                                    # ... and nowhere here
        self.assertNotIn(MARKER, "\n".join(self.log.lines))
        self.assertNotIn(CHAT_KEY, "\n".join(self.log.lines))


def helpers_secret(name):
    import helpers
    return helpers.SECRET_VALUES[name]
