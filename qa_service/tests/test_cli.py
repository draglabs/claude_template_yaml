import io
import json
import os
import stat
import subprocess
import sys
import unittest

import helpers
from qa import signin
from qa.cli import main
from qa.registry import Registry

BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "qa-service")
LONG_PASSWORD = "an entirely made-up passphrase"


class Run:
    def __init__(self, argv, env, stdin="", weak_ok=True):
        self.out, self.err = io.StringIO(), io.StringIO()
        self.served = []
        self.code = main(argv, env, io.StringIO(stdin), self.out, self.err,
                         serve_fn=lambda app, host, port: self.served.append((app, host, port)),
                         min_n=helpers.TEST_MIN_N if weak_ok else signin.MIN_SCRYPT_N)

    @property
    def shown(self):
        return self.out.getvalue() + self.err.getvalue()


class UserCommandTest(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.add_project("alpha", users={"bob": helpers.hash_for("bobs own password")})
        self.secrets_path = os.path.join(self.secrets, "alpha.json")

    def users(self):
        with open(self.secrets_path) as handle:
            return json.load(handle)["users"]

    def test_adds_a_user_with_a_password_read_from_standard_input(self):
        run = Run(["user", "alpha", "Alice"], self.env(), LONG_PASSWORD + "\n")
        self.assertEqual(run.code, 0, run.shown)
        stored = self.users()["alice"]
        self.assertTrue(signin.verify_password(stored, LONG_PASSWORD))
        self.assertTrue(stored.startswith("scrypt$131072$8$1$"))
        self.assertIn("alice", run.out.getvalue())

    def test_never_prints_the_password_or_its_hash(self):
        run = Run(["user", "alpha", "alice"], self.env(), LONG_PASSWORD + "\n")
        self.assertNotIn(LONG_PASSWORD, run.shown)
        self.assertNotIn(self.users()["alice"], run.shown)
        for bad in (["user", "alpha", "alice", LONG_PASSWORD], ["user", "alpha", "alice", "--password", LONG_PASSWORD],
                    ["user", "alpha", "alice", "--password=" + LONG_PASSWORD]):
            run = Run(bad, self.env(), "")
            self.assertEqual(run.code, 2)
            self.assertNotIn(LONG_PASSWORD, run.shown)

    def test_the_plain_password_is_not_in_the_file(self):
        Run(["user", "alpha", "alice"], self.env(), LONG_PASSWORD + "\n")
        with open(self.secrets_path) as handle:
            self.assertNotIn(LONG_PASSWORD, handle.read())

    def test_changing_a_password_replaces_it_and_keeps_everything_else(self):
        with open(self.secrets_path) as handle:
            before = json.load(handle)
        Run(["user", "alpha", "bob"], self.env(), "a brand new passphrase\n")
        with open(self.secrets_path) as handle:
            after = json.load(handle)
        self.assertTrue(signin.verify_password(after["users"]["bob"], "a brand new passphrase"))
        self.assertFalse(signin.verify_password(after["users"]["bob"], "bobs own password"))
        for key in before:
            if key != "users":
                self.assertEqual(before[key], after[key])

    def test_the_file_stays_private_to_its_owner(self):
        Run(["user", "alpha", "alice"], self.env(), LONG_PASSWORD + "\n")
        self.assertEqual(stat.S_IMODE(os.stat(self.secrets_path).st_mode), 0o600)
        self.assertEqual(os.listdir(self.secrets), ["alpha.json"])

    def test_a_running_service_sees_the_new_user_without_a_restart(self):
        registry = self.load_registry()
        Run(["user", "alpha", "alice"], self.env(), LONG_PASSWORD + "\n")
        self.assertIn("alice", registry.users("alpha"))

    def test_refuses_what_it_should(self):
        cases = [
            (["user", "gamma", "alice"], LONG_PASSWORD, "gamma"),
            (["user", "alpha", "not a name"], LONG_PASSWORD, "username"),
            (["user", "alpha", "alice"], "", "password"),
            (["user", "alpha", "alice"], "short", "password"),
        ]
        for argv, stdin, word in cases:
            run = Run(argv, self.env(), stdin + "\n")
            self.assertEqual(run.code, 2, argv)
            self.assertIn(word, run.err.getvalue())
            self.assertNotIn("alice", self.users())

    def test_refuses_a_secrets_file_that_is_not_private(self):
        os.chmod(self.secrets_path, 0o644)
        run = Run(["user", "alpha", "alice"], self.env(), LONG_PASSWORD + "\n")
        self.assertEqual(run.code, 2)
        self.assertIn("alpha.json", run.err.getvalue())

    def test_refuses_a_user_the_service_would_not_load(self):
        run = Run(["user", "alpha", "alice"], self.env(), LONG_PASSWORD + "\n", weak_ok=False)   # bob's hash is cheap
        self.assertEqual(run.code, 2)
        self.assertNotIn("alice", self.users())

    def test_a_path_in_place_of_a_project_is_refused_before_it_is_opened(self):
        run = Run(["user", "../secrets/alpha", "bob"], self.env(), LONG_PASSWORD + "\n")
        self.assertEqual(run.code, 2)
        self.assertNotIn("board_key", run.shown)

    def test_a_stale_temporary_file_is_named(self):
        open(self.secrets_path + ".new", "w").close()
        run = Run(["user", "alpha", "alice"], self.env(), LONG_PASSWORD + "\n")
        self.assertEqual(run.code, 2)
        self.assertIn("alpha.json.new", run.err.getvalue())
        self.assertNotIn("Traceback", run.shown)

    def test_a_missing_secrets_file_is_not_made_up(self):
        os.remove(self.secrets_path)
        run = Run(["user", "alpha", "alice"], self.env(), LONG_PASSWORD + "\n")
        self.assertEqual(run.code, 2)
        self.assertFalse(os.path.exists(self.secrets_path))

    def test_a_missing_setting_is_named(self):
        env = self.env()
        del env["QA_SECRETS_DIR"]
        run = Run(["user", "alpha", "alice"], env, LONG_PASSWORD + "\n")
        self.assertEqual(run.code, 2)
        self.assertIn("QA_SECRETS_DIR", run.err.getvalue())


class ThreadsTest(unittest.TestCase):
    def test_the_server_is_given_eight_threads_explicitly(self):          # four before W-H4: a press may now hold one for 40 seconds
        from unittest import mock
        from qa import cli
        with mock.patch("waitress.serve") as serve:
            cli._serve(object(), "127.0.0.1", 3077)
        self.assertEqual(serve.call_args.kwargs["threads"], 8)


class ServeCommandTest(helpers.Workspace):
    def test_serve_starts_the_app_on_the_listen_address(self):
        self.add_project("alpha")
        run = Run(["serve"], self.env())
        self.assertEqual(run.code, 0, run.shown)
        app, host, port = run.served[0]
        self.assertEqual((host, port), ("127.0.0.1", 3077))
        self.assertTrue(callable(app))

    def test_each_missing_setting_stops_serve_with_its_name(self):
        self.add_project("alpha")
        for name in ("QA_LISTEN", "QA_PROJECTS_DIR", "QA_SECRETS_DIR", "QA_DATA_DIR"):
            env = self.env()
            del env[name]
            run = Run(["serve"], env)
            self.assertEqual(run.code, 2)
            self.assertIn(name, run.err.getvalue())
            self.assertEqual(run.served, [])

    def test_a_bad_directory_stops_serve_before_it_listens(self):
        self.add_project("alpha")
        os.chmod(self.secrets, 0o755)
        run = Run(["serve"], self.env())
        self.assertEqual(run.code, 2)
        self.assertEqual(run.served, [])

    def test_the_command_file_runs(self):
        result = subprocess.run([sys.executable, BIN, "serve"], capture_output=True, text=True,
                                env={"PATH": os.environ.get("PATH", "")})
        self.assertEqual(result.returncode, 2)
        self.assertIn("QA_LISTEN", result.stderr)


if __name__ == "__main__":
    unittest.main()
