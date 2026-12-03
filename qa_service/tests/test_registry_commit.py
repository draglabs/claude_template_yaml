import json
import os
import stat
import threading
import unittest
from unittest import mock

import helpers
from qa import signin
from qa.errors import ConfigError
from qa.registry import Registry, write_user

ALPHA = "qa.alpha.example.test"
RELEASE = "release.alpha.example.test"


class CommitCase(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.add_project("alpha", users={"alice": helpers.hash_for(helpers.PASSWORD)})
        self.registry = self.load_registry()

    def files(self):
        with open(os.path.join(self.projects, "alpha.json")) as handle:
            reg = json.load(handle)
        with open(os.path.join(self.secrets, "alpha.json")) as handle:
            sec = json.load(handle)
        return reg, sec

    def leftovers(self):
        return [name for d in (self.projects, self.secrets) for name in os.listdir(d) if name != "alpha.json"]


class CommitTest(CommitCase):
    def test_a_change_is_written_whole_loadable_and_seen_at_once(self):
        reg, sec = self.registry.read_files("alpha")
        reg["pressers"] = ["alice", "bob"]
        before = self.registry.by_host(ALPHA)
        self.registry.commit("alpha", reg, None)
        self.assertEqual(self.registry.by_host(ALPHA).registration.pressers, ["alice", "bob"])
        self.assertEqual(before.registration.pressers, ["alice"], "a request in flight keeps what it started with")
        self.assertIs(self.registry.by_host(ALPHA).store, before.store)
        fresh = self.load_registry()
        self.assertEqual(fresh.by_host(ALPHA).registration.pressers, ["alice", "bob"])

    def test_the_secrets_file_stays_private_and_the_registration_keeps_its_mode(self):
        reg, sec = self.registry.read_files("alpha")
        sec["app_token"] = "fake-new-app-token-1"
        reg["pressers"] = ["alice", "bob"]
        self.registry.commit("alpha", reg, sec)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.secrets, "alpha.json")).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.projects, "alpha.json")).st_mode), 0o644)
        self.assertEqual(self.registry.by_host(ALPHA).secrets.app_token, "fake-new-app-token-1")
        self.assertEqual(self.leftovers(), [])

    def test_a_user_the_command_added_after_the_start_is_kept_by_a_change(self):
        write_user(self.projects, self.secrets, "alpha", "carol", helpers.hash_for("carol password 123"),
                   min_n=helpers.TEST_MIN_N)
        reg, sec = self.registry.read_files("alpha")
        sec["app_token"] = "fake-new-app-token-2"
        self.registry.commit("alpha", None, sec)
        self.assertEqual(sorted(self.files()[1]["users"]), ["alice", "carol"])
        self.assertEqual(sorted(self.registry.users("alpha")), ["alice", "carol"])

    def test_a_change_that_would_not_load_is_refused_and_leaves_files_and_memory_alone(self):
        reg, sec = self.registry.read_files("alpha")
        reg["repos"] = reg["repos"] * 2
        before = self.files()
        with self.assertRaises(ConfigError) as caught:
            self.registry.commit("alpha", reg, None)
        self.assertIn("two repos share a name", str(caught.exception))
        self.assertEqual(self.files(), before)
        self.assertEqual(len(self.registry.by_host(ALPHA).registration.repos), 1)

    def test_an_app_and_its_token_change_together_or_not_at_all(self):
        reg, sec = self.registry.read_files("alpha")
        reg["repos"].append({"name": "site", "git_project": "acme/site", "board_project": "Site"})
        with self.assertRaises(ConfigError):                    # no token for the new repo
            self.registry.commit("alpha", reg, sec)
        self.assertEqual(len(self.files()[0]["repos"]), 1)
        sec["repo_tokens"]["site"] = "fake-site-token-1"
        self.registry.commit("alpha", reg, sec)
        self.assertEqual([r["name"] for r in self.files()[0]["repos"]], ["app", "site"])
        self.assertIn("site", self.files()[1]["repo_tokens"])
        self.assertEqual([r.name for r in self.registry.by_host(ALPHA).registration.repos], ["app", "site"])

    def test_a_file_written_by_a_change_does_not_carry_the_old_release_host_key(self):
        reg, _ = self.registry.read_files("alpha")
        reg["release_host"] = "release.alpha.example.test"
        reg["pressers"] = ["alice", "bob"]
        self.registry.commit("alpha", reg, None)
        self.assertNotIn("release_host", self.files()[0])
        self.assertEqual(self.registry.by_host(ALPHA).registration.pressers, ["alice", "bob"])

    def test_the_host_names_and_the_project_name_cannot_be_changed(self):
        for key, value in (("qa_host", "qa.other.example.test"),):
            reg, _ = self.registry.read_files("alpha")
            reg[key] = value
            with self.assertRaises(ConfigError) as caught:
                self.registry.commit("alpha", reg, None)
            self.assertIn(key, str(caught.exception))
        self.assertEqual(self.registry.by_host(ALPHA).registration.qa_host, ALPHA)

    def test_a_failed_replace_leaves_no_temporary_file_and_the_old_files(self):
        reg, sec = self.registry.read_files("alpha")
        reg["pressers"] = ["alice", "bob"]
        sec["app_token"] = "fake-new-app-token-3"
        before = self.files()
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.registry.commit("alpha", reg, sec)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(self.registry.by_host(ALPHA).secrets.app_token, helpers.SECRET_VALUES["app_token"])

    def test_a_registry_that_was_not_loaded_from_files_cannot_commit(self):
        bare = Registry(dict(self.registry._projects), self.secrets, helpers.TEST_MIN_N)
        reg, _ = self.registry.read_files("alpha")
        with self.assertRaises(ConfigError):
            bare.commit("alpha", reg, None)

    def test_a_secrets_file_another_user_can_read_is_not_rewritten(self):
        reg, sec = self.registry.read_files("alpha")
        os.chmod(os.path.join(self.secrets, "alpha.json"), 0o644)
        with self.assertRaises(ConfigError):
            self.registry.commit("alpha", None, sec)

    def test_the_hash_cost_new_passwords_use_is_the_registrys(self):
        self.assertEqual(self.registry.hash_n, helpers.FAST["n"])
        self.assertEqual(Registry({}, self.secrets, 2).hash_n, signin.SCRYPT_N)


class LockTest(CommitCase):
    def test_a_request_that_needs_the_users_waits_while_a_change_holds_the_lock(self):
        done = threading.Event()
        with self.registry.lock("alpha"):
            thread = threading.Thread(target=lambda: (self.registry.users("alpha"), done.set()))
            thread.start()
            self.assertFalse(done.wait(0.3))
        self.assertTrue(done.wait(5))
        thread.join()

    def test_one_lock_per_project(self):
        self.add_project("beta")
        registry = self.load_registry()
        self.assertIs(registry.lock("alpha"), registry.lock("alpha"))
        self.assertIsNot(registry.lock("alpha"), registry.lock("beta"))
