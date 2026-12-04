"""The chat key in a project's secrets file: known to the loader, optional, and among the values every host's words are redacted of."""
import unittest

import helpers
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

    def test_it_must_be_a_string(self):
        self.add_project("alpha", secret_changes={"qa_chatbot_api_key_anthropic": 12})
        with self.assertRaises(ConfigError):
            self.load_registry()


if __name__ == "__main__":
    unittest.main()
