import unittest

import helpers  # noqa: F401  (puts the package on the path)

from qa.config import Settings
from qa.errors import ConfigError

FULL = {"QA_LISTEN": "127.0.0.1:3077", "QA_PROJECTS_DIR": "/p", "QA_SECRETS_DIR": "/s", "QA_DATA_DIR": "/d"}


class SettingsTest(unittest.TestCase):
    def test_reads_every_setting(self):
        settings = Settings.from_env(FULL)
        self.assertEqual((settings.listen_host, settings.listen_port), ("127.0.0.1", 3077))
        self.assertEqual((settings.projects_dir, settings.secrets_dir, settings.data_dir), ("/p", "/s", "/d"))
        self.assertIsNone(settings.framework_commit)

    def test_each_missing_setting_stops_with_its_name(self):
        for name in FULL:
            env = {k: v for k, v in FULL.items() if k != name}
            with self.assertRaises(ConfigError) as caught:
                Settings.from_env(env)
            self.assertIn(name, str(caught.exception))

    def test_an_empty_setting_is_missing(self):
        with self.assertRaises(ConfigError) as caught:
            Settings.from_env(dict(FULL, QA_DATA_DIR="  "))
        self.assertIn("QA_DATA_DIR", str(caught.exception))

    def test_listen_must_be_host_and_port(self):
        for bad in ("3077", "host:", ":3077", "host:abc", "host:0", "host:\u00b2", "host:\u0663"):
            with self.assertRaises(ConfigError) as caught:
                Settings.from_env(dict(FULL, QA_LISTEN=bad))
            self.assertIn("QA_LISTEN", str(caught.exception))

    def test_framework_commit_is_optional(self):
        self.assertEqual(Settings.from_env(dict(FULL, QA_FRAMEWORK_COMMIT="abc123")).framework_commit, "abc123")


if __name__ == "__main__":
    unittest.main()
