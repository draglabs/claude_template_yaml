import json
import os
import unittest

import helpers
from qa.errors import ConfigError
from qa import signin
from qa.registry import Registry, write_user


def load(ws):
    return Registry.load(ws.projects, ws.secrets, ws.data, min_n=helpers.TEST_MIN_N)


class RegistryTest(helpers.Workspace):
    def test_loads_each_project_with_its_secrets(self):
        self.add_project("alpha", users={"alice": helpers.hash_for(helpers.PASSWORD)})
        self.add_project("beta")
        registry = load(self)
        self.assertEqual(sorted(registry.names()), ["alpha", "beta"])
        project = registry.by_host("qa.alpha.example.test")
        self.assertEqual(project.registration.project, "alpha")
        self.assertEqual(project.registration.repos[0].name, "app")
        repo = project.registration.repos[0]
        self.assertEqual((repo.board_project, repo.dev_status_url, repo.prod_status_url),
                         ("App", "https://dev.alpha.example.test/qa/status", "https://alpha.example.test/qa/status"))
        self.assertEqual(project.registration.git_api_url, "https://git.example.test/api/v4")
        self.assertEqual(project.registration.pressers, ["alice"])
        self.assertEqual(project.secrets.board_key, helpers.SECRET_VALUES["board_key"])

    def test_the_one_host_reaches_the_project_and_nothing_else_does(self):
        self.add_project("alpha")
        self.add_project("beta")
        registry = load(self)
        self.assertEqual(registry.by_host("qa.alpha.example.test").registration.project, "alpha")
        self.assertEqual(registry.by_host("QA.Alpha.Example.Test:443").registration.project, "alpha")
        for unknown in ("release.alpha.example.test", "qa.gamma.example.test", "", None, "alpha", "qa.alpha.example.test.evil.test"):
            self.assertIsNone(registry.by_host(unknown), unknown)

    def test_a_registration_may_have_several_repos(self):
        repos = [{"name": n, "git_project": "acme/" + n, "board_project": n.title()}
                 for n in ("app", "worker")]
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
        self.add_project("alpha", repos=[{"name": "app", "git_project": "a/b", "board_project": "B",
                                          "version_url": "https://x.example.test/v", "nope": 1}])
        with self.assertRaises(ConfigError) as caught:
            load(self)
        self.assertIn("nope", str(caught.exception))
        self.assertIn("version_url", str(caught.exception))         # the old keys are unknown now

    def test_a_repo_with_no_status_address_is_allowed_and_each_address_is_optional(self):
        repos = [{"name": "plugin", "git_project": "acme/plugin", "board_project": "Plugin"},
                 {"name": "web", "git_project": "acme/web", "board_project": "Web", "dev_status_url": "https://d.example.test/s"}]
        self.add_project("alpha", repos=repos)
        loaded = load(self).by_host("qa.alpha.example.test").registration.repos
        self.assertEqual([(r.dev_status_url, r.prod_status_url) for r in loaded], [(None, None), ("https://d.example.test/s", None)])

    def test_a_repo_must_name_its_board_project_and_git_project(self):
        for missing in ("board_project", "git_project"):
            repo = {"name": "app", "git_project": "a/b", "board_project": "B"}
            del repo[missing]
            self.add_project("alpha", repos=[repo])
            with self.assertRaises(ConfigError) as caught:
                load(self)
            self.assertIn(missing, str(caught.exception))

    def test_every_address_the_service_sends_a_key_to_must_be_https(self):
        board = helpers.registration("alpha")["board"]
        cases = {
            "board": {"board": dict(board, base_url="http://board.example.test")},
            "dev_status_url": {"repos": [{"name": "app", "git_project": "a/b", "board_project": "B", "dev_status_url": "http://d.example.test/s"}]},
            "prod_status_url": {"repos": [{"name": "app", "git_project": "a/b", "board_project": "B", "prod_status_url": "ftp://d.example.test/s"}]},
            "git_api_url": {"git_api_url": "http://git.example.test/api/v4"},
            "userinfo": {"git_api_url": "https://user:pw@git.example.test/api/v4"},
            "no host": {"git_api_url": "https:///api"},
        }
        for name, changes in cases.items():
            self.add_project("alpha", **changes)
            with self.assertRaises(ConfigError, msg=name) as caught:
                load(self)
            self.assertNotIn("pw@", str(caught.exception))
            self.assertIn("https", str(caught.exception), name)

    def test_the_git_host_address_is_required(self):
        self.add_project("alpha")
        path = os.path.join(self.projects, "alpha.json")
        with open(path) as handle:
            data = json.load(handle)
        del data["git_api_url"]
        helpers.write_json(path, data, 0o644)
        with self.assertRaises(ConfigError) as caught:
            load(self)
        self.assertIn("git_api_url", str(caught.exception))

    def test_a_missing_registration_key_is_an_error_that_names_it(self):
        self.add_project("alpha")
        path = os.path.join(self.projects, "alpha.json")
        with open(path) as handle:
            data = json.load(handle)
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

    def test_a_registration_that_still_has_release_host_loads_with_the_key_ignored_and_one_log_line(self):
        self.add_project("alpha", release_host="release.alpha.example.test")
        with self.assertLogs("qa", "WARNING") as logged:
            registry = load(self)
        self.assertEqual(len(logged.output), 1)
        self.assertIn("release_host", logged.output[0])
        self.assertIn("ignored", logged.output[0])
        self.assertNotIn("release.alpha.example.test", logged.output[0])
        self.assertIsNone(registry.by_host("release.alpha.example.test"))
        self.assertEqual(registry.by_host("qa.alpha.example.test").registration.project, "alpha")
        self.assertFalse(hasattr(registry.current("alpha").registration, "release_host"))

    def test_every_other_unknown_key_is_still_an_error(self):
        self.add_project("alpha", release_host="release.alpha.example.test", release_hosts="x")
        with self.assertRaises(ConfigError) as caught:
            load(self)
        self.assertIn("release_hosts", str(caught.exception))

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

    def test_a_stored_hash_below_the_floor_stops_the_service_without_quoting_it(self):
        weak = helpers.hash_for(helpers.PASSWORD)
        self.add_project("alpha", users={"alice": weak})
        with self.assertRaises(ConfigError) as caught:
            Registry.load(self.projects, self.secrets, self.data)   # the service's own floor
        self.assertIn("alice", str(caught.exception))
        self.assertNotIn(weak.split("$")[5], str(caught.exception))

    def test_a_secret_value_in_a_bad_entry_is_not_in_any_part_of_the_error(self):
        import traceback
        self.add_project("alpha", users={"alice": "scrypt$SUPERSECRETPIECE$8$1$AAAA$AAAA"})
        try:
            load(self)
        except ConfigError as exc:
            text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        self.assertNotIn("SUPERSECRETPIECE", text)
        with open(os.path.join(self.secrets, "alpha.json"), "w") as handle:
            handle.write('{"board_key": "SUPERSECRETPIECE" oops')
        try:
            load(self)
        except ConfigError as exc:
            text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        self.assertNotIn("SUPERSECRETPIECE", text)

    def test_dev_origins_must_be_plain_https_origins(self):
        for bad in ("https://a.example.test; script-src *", "https://a.example.test x", "http://a.example.test",
                    "https://a.example.test/path", "*", "https://", "https://a.example.test:99999x",
                    "https://a.example.test\n"):
            self.add_project("alpha", dev_origins=[bad])
            with self.assertRaises(ConfigError, msg=bad) as caught:
                load(self)
            self.assertIn("dev_origins", str(caught.exception))
        self.add_project("alpha", dev_origins=["https://a.example.test", "https://b.example.test:8443"])
        load(self)

    def test_the_secrets_directory_is_checked_again_when_users_are_read(self):
        self.add_project("alpha")
        registry = load(self)
        os.chmod(self.secrets, 0o755)
        with self.assertRaises(ConfigError):
            registry.users("alpha")

    def test_a_host_port_must_be_ascii_digits(self):
        self.add_project("alpha")
        registry = load(self)
        self.assertIsNone(registry.by_host("qa.alpha.example.test:\u00b2"))
        self.assertIsNone(registry.by_host("qa.alpha.example.test:\u0663"))
        self.assertIsNotNone(registry.by_host("qa.alpha.example.test:8443"))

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


class WriteUserTest(helpers.Workspace):
    def call(self, project="alpha", username="alice", stored=None):
        write_user(self.projects, self.secrets, project, username, stored or helpers.hash_for(helpers.PASSWORD),
                   min_n=helpers.TEST_MIN_N)

    def test_a_project_name_is_checked_before_any_file_is_opened(self):
        self.add_project("alpha")
        for bad in ("../secrets/alpha", "..", "Alpha", "a/b", ""):
            with self.assertRaises(ConfigError) as caught:
                self.call(project=bad)
            self.assertNotIn("alice", str(caught.exception))

    def test_a_stale_temporary_file_is_a_named_error_not_a_traceback(self):
        self.add_project("alpha")
        stale = os.path.join(self.secrets, "alpha.json.new")
        open(stale, "w").close()
        with self.assertRaises(ConfigError) as caught:
            self.call()
        self.assertIn("alpha.json.new", str(caught.exception))

    def test_it_writes_the_user(self):
        self.add_project("alpha")
        self.call()
        self.assertIn("alice", load(self).by_host("qa.alpha.example.test").secrets.users)


if __name__ == "__main__":
    unittest.main()
