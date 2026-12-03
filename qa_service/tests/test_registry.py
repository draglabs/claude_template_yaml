import json
import os
import unittest

import helpers
from qa.errors import ConfigError
from qa.registry import Registry


def load(ws):
    return Registry.load(ws.projects, ws.secrets, ws.data)


class RegistryTest(helpers.Workspace):
    def test_loads_each_project_with_its_secrets(self):
        self.add_project("alpha", users={"alice": helpers.hash_for(helpers.PASSWORD)})
        self.add_project("beta")
        registry = load(self)
        self.assertEqual(sorted(registry.names()), ["alpha", "beta"])
        project = registry.by_host("qa.alpha.example.test")
        self.assertEqual(project.registration.project, "alpha")
        self.assertEqual(project.registration.repos[0].name, "app")
        self.assertEqual(project.registration.repos[0].flags_url, "https://dev.alpha.example.test/qa/flags")
        self.assertEqual(project.registration.pressers, ["alice"])
        self.assertEqual(project.secrets.board_key, helpers.SECRET_VALUES["board_key"])

    def test_both_hosts_reach_the_project_and_nothing_else_does(self):
        self.add_project("alpha")
        self.add_project("beta")
        registry = load(self)
        self.assertEqual(registry.by_host("release.alpha.example.test").registration.project, "alpha")
        self.assertEqual(registry.by_host("QA.Alpha.Example.Test:443").registration.project, "alpha")
        for unknown in ("qa.gamma.example.test", "", None, "alpha", "qa.alpha.example.test.evil.test"):
            self.assertIsNone(registry.by_host(unknown), unknown)

    def test_a_registration_may_have_several_repos(self):
        repos = [{"name": n, "git_project": "acme/" + n, "version_url": "https://x.example.test/v",
                  "flags_url": "https://x.example.test/f"} for n in ("app", "worker")]
        self.add_project("alpha", repos=repos)
        write = os.path.join(self.secrets, "alpha.json")
        helpers.write_json(write, helpers.secrets_for(repo_tokens={"app": "t1", "worker": "t2"}))
        self.assertEqual([r.name for r in load(self).by_host("qa.alpha.example.test").registration.repos],
                         ["app", "worker"])

    def test_an_unknown_registration_key_is_an_error_that_names_it(self):
        self.add_project("alpha", surprise=1)
        with self.assertRaises(ConfigError) as caught:
            load(self)
        self.assertIn("surprise", str(caught.exception))
        self.assertIn("alpha.json", str(caught.exception))

    def test_an_unknown_key_inside_board_or_a_repo_is_an_error(self):
        board = helpers.registration("alpha")["board"]
        self.add_project("alpha", board=dict(board, extra="x"))
        with self.assertRaises(ConfigError) as caught:
            load(self)
        self.assertIn("extra", str(caught.exception))
        self.add_project("alpha", repos=[{"name": "app", "git_project": "a/b", "version_url": "u",
                                          "flags_url": "f", "nope": 1}])
        with self.assertRaises(ConfigError) as caught:
            load(self)
        self.assertIn("nope", str(caught.exception))

    def test_a_missing_registration_key_is_an_error_that_names_it(self):
        self.add_project("alpha")
        path = os.path.join(self.projects, "alpha.json")
        data = json.load(open(path))
        del data["pressers"]
        helpers.write_json(path, data, 0o644)
        with self.assertRaises(ConfigError) as caught:
            load(self)
        self.assertIn("pressers", str(caught.exception))

    def test_optional_keys_may_be_left_out(self):
        self.add_project("alpha")
        project = load(self).by_host("qa.alpha.example.test")
        self.assertIsNone(project.registration.harness_webhook)
        self.assertIsNone(project.registration.look)

    def test_the_name_must_match_the_file_and_be_plain(self):
        self.add_project("alpha", project="beta")
        with self.assertRaises(ConfigError):
            load(self)
        self.add_project("alpha", project="alpha")
        helpers.write_json(os.path.join(self.projects, "../x.json"), {}, 0o644)  # outside; ignored
        for bad in ("Alpha", "al pha", ".."):
            self.add_project("alpha", project=bad)
            with self.assertRaises(ConfigError):
                load(self)

    def test_two_projects_may_not_claim_one_host(self):
        self.add_project("alpha")
        self.add_project("beta", qa_host="qa.alpha.example.test")
        with self.assertRaises(ConfigError) as caught:
            load(self)
        self.assertIn("qa.alpha.example.test", str(caught.exception))

    def test_the_two_hosts_of_a_project_differ(self):
        self.add_project("alpha", release_host="qa.alpha.example.test")
        with self.assertRaises(ConfigError):
            load(self)

    def test_no_registrations_is_an_error(self):
        with self.assertRaises(ConfigError) as caught:
            load(self)
        self.assertIn(self.projects, str(caught.exception))

    def test_a_missing_secrets_file_is_an_error_naming_it(self):
        self.add_project("alpha")
        os.remove(os.path.join(self.secrets, "alpha.json"))
        with self.assertRaises(ConfigError) as caught:
            load(self)
        self.assertIn("alpha.json", str(caught.exception))

    def test_an_unknown_or_missing_secrets_key_is_an_error_naming_the_key_only(self):
        self.add_project("alpha")
        path = os.path.join(self.secrets, "alpha.json")
        helpers.write_json(path, dict(helpers.secrets_for(), mystery="do-not-print-this"))
        with self.assertRaises(ConfigError) as caught:
            load(self)
        self.assertIn("mystery", str(caught.exception))
        self.assertNotIn("do-not-print-this", str(caught.exception))
        data = helpers.secrets_for()
        del data["app_token"]
        helpers.write_json(path, data)
        with self.assertRaises(ConfigError) as caught:
            load(self)
        self.assertIn("app_token", str(caught.exception))

    def test_repo_tokens_must_cover_exactly_the_registered_repos(self):
        self.add_project("alpha")
        helpers.write_json(os.path.join(self.secrets, "alpha.json"), helpers.secrets_for(repo_tokens={"other": "t"}))
        with self.assertRaises(ConfigError):
            load(self)

    def test_a_malformed_hash_is_an_error_that_does_not_print_it(self):
        self.add_project("alpha", users={"alice": "not-a-hash-SECRETISH"})
        with self.assertRaises(ConfigError) as caught:
            load(self)
        self.assertIn("alice", str(caught.exception))
        self.assertNotIn("SECRETISH", str(caught.exception))

    def test_invalid_json_does_not_quote_the_file(self):
        self.add_project("alpha")
        path = os.path.join(self.secrets, "alpha.json")
        with open(path, "w") as handle:
            handle.write('{"board_key": "leaky-value-123" oops')
        with self.assertRaises(ConfigError) as caught:
            load(self)
        self.assertNotIn("leaky-value-123", str(caught.exception))

    def test_a_secrets_file_another_user_can_read_stops_the_service(self):
        self.add_project("alpha")
        for mode in (0o644, 0o640, 0o604, 0o660):
            os.chmod(os.path.join(self.secrets, "alpha.json"), mode)
            with self.assertRaises(ConfigError) as caught:
                load(self)
            self.assertIn("alpha.json", str(caught.exception))

    def test_a_secrets_or_data_directory_another_user_can_read_stops_the_service(self):
        self.add_project("alpha")
        for directory in (self.secrets, self.data):
            os.chmod(directory, 0o755)
            with self.assertRaises(ConfigError) as caught:
                load(self)
            self.assertIn(directory, str(caught.exception))
            os.chmod(directory, 0o750)
            with self.assertRaises(ConfigError):
                load(self)
            os.chmod(directory, 0o700)
        load(self)

    def test_a_missing_directory_is_an_error(self):
        self.add_project("alpha")
        os.rmdir(self.data)
        with self.assertRaises(ConfigError) as caught:
            load(self)
        self.assertIn(self.data, str(caught.exception))

    def test_secrets_never_show_in_a_repr(self):
        self.add_project("alpha", users={"alice": helpers.hash_for(helpers.PASSWORD)})
        project = load(self).by_host("qa.alpha.example.test")
        shown = repr(project.secrets) + repr(project) + str(project.secrets)
        for value in helpers.SECRET_VALUES.values():
            self.assertNotIn(value, shown)
        self.assertNotIn("scrypt$", shown)

    def test_each_project_gets_its_own_store_file(self):
        self.add_project("alpha")
        self.add_project("beta")
        registry = load(self)
        self.assertEqual(registry.by_host("qa.alpha.example.test").store.path, os.path.join(self.data, "alpha.sqlite3"))
        self.assertEqual(registry.by_host("qa.beta.example.test").store.path, os.path.join(self.data, "beta.sqlite3"))

    def test_users_are_read_afresh_so_the_command_takes_effect_without_a_restart(self):
        self.add_project("alpha")
        registry = load(self)
        self.assertEqual(registry.users("alpha"), {})
        helpers.write_json(os.path.join(self.secrets, "alpha.json"),
                           helpers.secrets_for(users={"alice": helpers.hash_for(helpers.PASSWORD)}))
        self.assertEqual(list(registry.users("alpha")), ["alice"])


if __name__ == "__main__":
    unittest.main()
