"""The chat key in a project's secrets file: known to the loader, optional, redacted like every other secret."""
import os
import unittest

import helpers
from qa import redact
from qa.errors import ConfigError

CHAT_KEY = "fake-chat-key-for-the-loader-31f7a2"


class ChatKeyInTheSecretsFileTest(helpers.Workspace):
    def test_a_project_without_it_loads_and_has_no_chat_key(self):
        self.add_project("alpha")
        project = self.load_registry().current("alpha")
        self.assertEqual(project.secrets.chat_key, "")

    def test_a_project_with_it_loads_and_holds_it(self):
        self.add_project("alpha", secret_changes={"qa_chatbot_api_key_anthropic": CHAT_KEY})
        project = self.load_registry().current("alpha")
        self.assertEqual(project.secrets.chat_key, CHAT_KEY)
        self.assertIn(CHAT_KEY, project.secrets.all_values())
        self.assertNotIn(CHAT_KEY, repr(project.secrets))

    def test_another_unknown_key_is_still_an_error(self):
        self.add_project("alpha", secret_changes={"qa_chatbot_api_key_openai": CHAT_KEY})
        with self.assertRaises(ConfigError) as caught:
            self.load_registry()
        self.assertNotIn(CHAT_KEY, str(caught.exception))

    def test_it_must_be_a_string(self):
        self.add_project("alpha", secret_changes={"qa_chatbot_api_key_anthropic": 12})
        with self.assertRaises(ConfigError):
            self.load_registry()

    def test_what_a_host_says_is_redacted_of_it(self):
        self.add_project("alpha", secret_changes={"qa_chatbot_api_key_anthropic": CHAT_KEY})
        project = self.load_registry().current("alpha")
        said = redact.redact("the key %s was refused" % CHAT_KEY, project.secrets.all_values())
        self.assertNotIn(CHAT_KEY, said)
        self.assertIn(redact.REMOVED, said)

    def test_the_example_secrets_file_lists_it(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples", "secrets.example.json")
        with open(path, encoding="utf-8") as handle:
            self.assertIn('"qa_chatbot_api_key_anthropic"', handle.read())


if __name__ == "__main__":
    unittest.main()
