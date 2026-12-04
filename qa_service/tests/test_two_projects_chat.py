"""The board chat (W-H5) with two projects in one process: one project's key, tickets, kept reads, counts and limits are never
used for the other, and no secret of either leaks anywhere."""
import json

import helpers  # noqa: F401
from qa import chat, chat_flow
from twin_case import ALPHA, BETA, TwinCase


class TwoProjectsChatTest(TwinCase):
    def setUp(self):
        super().setUp()
        for spec in self.specs.values():
            self.sign_in(spec)
            self.client.get("/", spec.qa)           # each keeps its own list
            self.drain()

    def without_key(self, spec):
        """Takes the chat key out of one project's secrets file, as the registry keeps it."""
        with self.registry.lock(spec.name):
            _, secrets = self.registry.read_files(spec.name)
            del secrets["qa_chatbot_api_key_anthropic"]
            self.registry.commit(spec.name, None, secrets)
        self.assertEqual(self.registry.current(spec.name).secrets.chat_key, "")

    def ask(self, spec, text):
        response = self.post(spec, "/chat", conversation=json.dumps([{"role": "user", "content": text}]))
        lines = [json.loads(one) for one in response.text.splitlines() if one.startswith("{")]
        return response.status, lines

    def material(self, spec):
        request = self.fake.model(spec.name).requests[-1]
        content = request.messages[-1]["content"]
        return request, [json.loads(one) for one in content[0]["text"].splitlines() if one.startswith("{")] if isinstance(content, list) else []

    def test_a_project_without_a_key_has_no_chat_while_the_other_with_its_key_works(self):
        self.without_key(BETA)
        with self.only(ALPHA):
            self.assertIn("data-qa-chat", self.client.get("/", ALPHA.qa).text)
            self.assertEqual(self.ask(ALPHA, "hello")[0], 200)
        self.assertNotIn("data-qa-chat", self.client.get("/", BETA.qa).text)
        self.assertEqual(self.ask(BETA, "hello"), (400, [{"t": "stop", "sentence": chat.NO_KEY}]))
        self.assertEqual(self.fake.model(BETA.name).requests, [])
        self.assertEqual(len(self.fake.model(ALPHA.name).requests), 1)      # alpha's key was not used for beta's question
        self.assertIn("The board chat</h2>", self.client.get("/settings", BETA.qa).text)

    def test_a_question_reads_only_its_own_board_with_its_own_key_and_asks_its_own_model(self):
        with self.only(ALPHA):
            status, lines = self.ask(ALPHA, "what are %s and %s?" % (ALPHA.ticket(1), BETA.ticket(1)))
        self.assertEqual(status, 200)
        self.assertEqual(lines[-1]["t"], "done")
        request, rows = self.material(ALPHA)
        self.assertEqual([(one["identifier"], one["state"]) for one in rows],
                         [(ALPHA.ticket(1), "found on this project's board"), (BETA.ticket(1), chat.STATE_WORDS[chat.NOT_OURS])])
        self.assertIn("The project: alpha", request.system_board)
        everything = json.dumps([request.system_board, list(request.messages)])
        for never in ("beta", BETA.planning, BETA.company, BETA.board_url, BETA.tid(1)) + tuple(BETA.all_markers()) + tuple(ALPHA.all_markers()):
            self.assertNotIn(never, everything)
        self.assertEqual(self.fake.model(BETA.name).requests, [])

    def test_kept_reads_counts_ceilings_and_open_answers_are_each_projects_own(self):
        self.store(ALPHA).set_chat_ceiling(1, (self.clock(), "sam", "chat daily ceiling: 1 messages"))
        self.assertEqual(self.ask(ALPHA, ALPHA.ticket(1))[0], 200)
        self.assertEqual(self.ask(ALPHA, "again")[1], [{"t": "stop", "sentence": chat.CEILING % 1}])
        with self.only(BETA):
            self.assertEqual(self.ask(BETA, BETA.ticket(1))[0], 200)
        self.assertEqual(len(self.store(ALPHA).chat_rows(10)), 1)
        self.assertEqual([one.username for one in self.store(BETA).chat_rows(10)], ["sam"])
        state = chat_flow.ChatState(self.clock)
        state.keep("alpha", chat.Read("X-1", chat.FOUND, title="alpha's"))
        self.assertIsNone(state.cached("beta", "X-1"))
        for _ in range(chat_flow.MAX_OPEN_PER_PROJECT):
            self.assertTrue(state.take("alpha"))
        self.assertFalse(state.take("alpha"))
        self.assertEqual(state.take("beta"), chat_flow.MAX_OPEN_TOTAL > chat_flow.MAX_OPEN_PER_PROJECT)

    def test_setting_one_projects_key_tries_and_writes_only_that_project(self):
        new = "MK-alpha-new-chat-key-9d2e41"
        self.expect["alpha"]["qa_chatbot_api_key_anthropic"] = new      # the try is made with the new key, on the candidate
        with self.only(ALPHA):
            response = self.post(ALPHA, "/settings/secret", kind="chat_key", value=new, csrf_token=self.csrf(ALPHA.qa, "/settings"))
        self.assertEqual(response.status, 200)
        self.assertEqual(self.registry.current("alpha").secrets.chat_key, new)
        self.assertEqual(self.fake.model("alpha").key_tries, 1)
        self.assertEqual(self.fake.model("beta").key_tries, 0)
        self.assert_no_marker_leaks({"alpha": [new]})

    def test_no_secret_of_either_project_leaks_through_the_chat(self):
        for spec in self.specs.values():
            self.ask(spec, "%s please" % spec.ticket(1))
        self.client.get("/settings", ALPHA.qa)
        self.client.get("/settings", BETA.qa)
        self.assert_no_marker_leaks()
