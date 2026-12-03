import json
import os
import time

import helpers
from qa.errors import ConfigError
from qa.registry import Registry, parse_registration


def parse(**changes):
    return parse_registration(helpers.registration("alpha", **changes), "alpha", "the registration")


def nested(depth):
    value = 1
    for _ in range(depth):
        value = [value]
    return value


class InternalAddressTest(helpers.Workspace):
    def test_an_address_that_is_an_ip_literal_localhost_or_a_single_word_is_refused_everywhere_an_address_is_kept(self):
        for host in ("127.0.0.1", "[::1]", "10.1.2.3", "localhost", "board", "2130706433", "[2001:db8::1]:8443"):
            url = "https://%s/x" % host
            for changes in ({"git_api_url": url}, {"harness_webhook": url},
                            {"board": dict(helpers.registration("a")["board"], base_url=url)},
                            {"repos": [{"name": "app", "git_project": "a/a", "board_project": "A", "dev_status_url": url}]},
                            {"repos": [{"name": "app", "git_project": "a/a", "board_project": "A", "prod_status_url": url}]}):
                with self.assertRaises(ConfigError, msg=url) as caught:
                    parse(**changes)
                self.assertIn("not an IP address, localhost or a single-word name", str(caught.exception))

    def test_a_host_that_hides_an_ip_address_behind_an_escape_or_odd_characters_is_refused(self):
        for host in ("127.0.0%2e1", "169.254.169%2e254", "10.0.0%2e5", "127.0.0%2E1", "127.0.0%252e1", "127.0.0.1%2e", "a\\.example.test",
                     "under_score.example.test", "-bad.example.test", "bad-.example.test", "a..example.test", "x" * 64 + ".example.test",
                     ("a" * 60 + ".") * 5 + "test"):
            with self.assertRaises(ConfigError, msg=host) as caught:
                parse(git_api_url="https://%s/x" % host)
            self.assertIn("not an IP address, localhost or a single-word name", str(caught.exception), host)

    def test_a_non_ascii_host_is_refused(self):
        with self.assertRaises(ConfigError):
            parse(git_api_url="https://caf\u00e9.example.test/x")

    def test_port_zero_is_refused(self):
        with self.assertRaises(ConfigError):
            parse(git_api_url="https://git.example.test:0/x")

    def test_a_name_with_a_dot_is_fine_and_so_is_a_port(self):
        parse(git_api_url="https://git.example.test:8443/api/v4", board=dict(helpers.registration("a")["board"], base_url="https://Board-2.example.test."), harness_webhook="https://hook.example.test/run")


class JsonBoundsTest(helpers.Workspace):
    def test_look_and_releases_are_bounded_in_depth_size_and_kind_of_number(self):
        parse(look={"a": nested(6)})
        for key, ok in (("look", {"a": nested(7)}), ("releases", [{"a": nested(6)}])):
            parse(**{key: ok})
        for key, bad in (("look", {"a": nested(8)}), ("releases", [{"a": nested(7)}]), ("look", {"a": "x" * 20000}),
                         ("look", {"a": float("nan")}), ("releases", [{"a": float("inf")}])):
            with self.assertRaises(ConfigError, msg=key) as caught:
                parse(**{key: bad})
            self.assertIn(key, str(caught.exception))
            self.assertIn("8 levels", str(caught.exception))

    def test_a_file_nested_too_deeply_is_a_sentence_not_a_crash(self):
        self.add_project("alpha")
        with open(os.path.join(self.projects, "alpha.json"), "w") as handle:
            handle.write(json.dumps(helpers.registration("alpha"))[:-1] + ', "look": {"a": ' + "[" * 5000 + "]" * 5000 + "}}")
        with self.assertRaises(ConfigError) as caught:
            self.load_registry()
        self.assertIn("8 levels", str(caught.exception))


class StaleTempTest(helpers.Workspace):
    def put(self, directory, name, age):
        path = os.path.join(directory, name)
        open(path, "w").close()
        os.utime(path, (time.time() - age, time.time() - age))
        return path

    def test_an_old_temporary_file_is_removed_at_start_and_before_a_write_but_a_fresh_one_is_not(self):
        self.add_project("alpha", users={})
        old = self.put(self.secrets, "alpha.json.deadbeef.new", 3600)
        old2 = self.put(self.projects, "alpha.json.cafe0000.new", 3600)
        fresh = self.put(self.secrets, "alpha.json.f00dfeed.new", 5)
        cli_stale = self.put(self.secrets, "alpha.json.new", 3600)       # the user command's own, which it reports itself
        registry = self.load_registry()
        self.assertFalse(os.path.exists(old) or os.path.exists(old2))
        self.assertTrue(os.path.exists(fresh) and os.path.exists(cli_stale))
        old3 = self.put(self.secrets, "alpha.json.0badc0de.new", 3600)
        reg, sec = registry.read_files("alpha")
        sec["app_token"] = "fake-new-app-token-9"
        registry.commit("alpha", None, sec)
        self.assertFalse(os.path.exists(old3))
        self.assertTrue(os.path.exists(fresh))
