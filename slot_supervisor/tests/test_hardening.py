"""Hostile input and the revised format: bounds, special files, the seed copy, needs and the rest."""
import os
import stat
import sys
import threading
import unittest

from helpers import GONE, TEMPLATE, SupervisorCase, write_raw, write_template
from slots.config import Settings
from slots.docker_runtime import MAX_STDOUT, STDERR_TAIL, _subprocess_run
from slots.errors import ConfigError, TemplateInvalid
from slots.seed import copy_seed
from slots.templates import (MAX_PROBLEMS, MAX_SENTENCE, is_image_reference, load_template)
from test_cli_config import ENV
from test_template import TemplateCase


def within(seconds, function):
    """Run `function` in a thread; fail instead of hanging if it does not return."""
    box = {}

    def target():
        try:
            box["value"] = function()
        except BaseException as exc:  # noqa: B902
            box["error"] = exc
    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        raise AssertionError("did not return within %s seconds" % seconds)
    if "error" in box:
        raise box["error"]
    return box["value"]


class BoundedRefusalTests(TemplateCase):
    def test_a_hostile_file_cannot_blow_up_the_message(self):
        name = "s" * 25000
        values = "".join("      K%d: 1\n" % n for n in range(2500))
        text = ("version: 1\nslots: 1\napp: {internal_port: 80, health_path: /}\nservices:\n  ? %s\n"
                "  : image: 'x'\n    environment:\n%s" % (name, values))
        self.assertLess(len(text), 64 * 1024)
        write_raw(self.templates, "t", text, seed=False)
        with self.assertRaises(TemplateInvalid) as caught:
            load_template(self.templates, "t")
        problems = caught.exception.problems
        self.assertLessEqual(len(problems), MAX_PROBLEMS + 1)
        self.assertTrue(all(len(p) <= MAX_SENTENCE for p in problems))
        self.assertLess(len(str(caught.exception)), 25000)
        self.assertEqual(problems[-1], "more refusals were not shown")

    def test_a_long_name_is_shortened_in_a_sentence(self):
        problems = self.problems(services={"S" * 5000: {"image": "x"}}, database=GONE, seed=False)
        self.assertTrue(all(len(p) < MAX_SENTENCE + 5 for p in problems))
        self.assertTrue(any("..." in p for p in problems))


class SpecialFileTests(SupervisorCase):
    def test_a_pipe_is_refused_and_never_waited_for(self):
        directory = os.path.join(self.templates, "t")
        os.makedirs(directory)
        os.mkfifo(os.path.join(directory, "slot.yaml"))
        with self.assertRaises(TemplateInvalid) as caught:
            within(5, lambda: load_template(self.templates, "t"))
        self.assertIn("regular file", str(caught.exception))

    def test_a_directory_is_refused_in_words_and_leaks_no_descriptor(self):
        os.makedirs(os.path.join(self.templates, "t", "slot.yaml"))
        before = len(os.listdir("/dev/fd")) if os.path.isdir("/dev/fd") else 0
        for _ in range(20):
            with self.assertRaises(TemplateInvalid) as caught:
                load_template(self.templates, "t")
        self.assertIn("regular file", str(caught.exception))
        if before:
            self.assertLessEqual(len(os.listdir("/dev/fd")), before + 1)

    def test_a_link_is_refused_even_to_a_good_template(self):
        write_template(self.templates, "good", services={"s": {"image": "x:1"}}, database=GONE, seed=False)
        directory = os.path.join(self.templates, "t")
        os.makedirs(directory)
        os.symlink(os.path.join(self.templates, "good", "slot.yaml"), os.path.join(directory, "slot.yaml"))
        with self.assertRaises(TemplateInvalid):
            load_template(self.templates, "t")
        os.remove(os.path.join(directory, "slot.yaml"))
        os.rename(os.path.join(self.templates, "good", "slot.yaml"), os.path.join(directory, "slot.yaml"))
        load_template(self.templates, "t")  # the same file, not a link, loads


class RunnerOutputTests(SupervisorCase):
    FLOOD = "import sys\nsys.stdout.write('o' * 30000000)\nsys.stderr.write('e' * 30000000 + 'END')\n"

    def test_stdout_is_dropped_and_stderr_keeps_a_tail(self):
        code, out, err = _subprocess_run([sys.executable, "-c", self.FLOOD], os.environ, None, 60, keep_stdout=False)
        self.assertEqual((code, out), (0, ""))
        self.assertLessEqual(len(err), STDERR_TAIL)
        self.assertTrue(err.endswith("END"))

    def test_stdout_that_is_used_and_over_the_cap_is_refused_not_cut(self):
        from slots.docker_runtime import OutputTooLarge
        with self.assertRaises(OutputTooLarge):
            _subprocess_run([sys.executable, "-c", self.FLOOD], os.environ, None, 60, keep_stdout=True)

    def test_a_timeout_stops_the_command(self):
        import subprocess
        with self.assertRaises(subprocess.TimeoutExpired):
            _subprocess_run([sys.executable, "-c", "import time; time.sleep(30)"], os.environ, None, 1)


class SeedCopyTests(SupervisorCase):
    def source(self):
        src = os.path.join(self.tmp, "src")
        os.makedirs(os.path.join(src, "sub"))
        for name, mode in (("a.sql", 0o4755), ("sub/b.sql", 0o600)):
            with open(os.path.join(src, name), "w") as handle:
                handle.write("x")
            os.chmod(os.path.join(src, name), mode)
        os.chmod(os.path.join(src, "sub"), 0o700)
        return src

    def test_modes_are_fixed(self):
        src, dst = self.source(), os.path.join(self.tmp, "dst")
        copy_seed(src, dst)
        modes = {n: stat.S_IMODE(os.stat(os.path.join(dst, n)).st_mode) for n in ("a.sql", "sub", "sub/b.sql", ".")}
        self.assertEqual(modes, {"a.sql": 0o644, "sub": 0o755, "sub/b.sql": 0o644, ".": 0o755})

    def test_nothing_but_plain_files_and_directories(self):
        for make in (lambda p: os.symlink("/etc/hosts", p), lambda p: os.mkfifo(p)):
            src = self.source()
            make(os.path.join(src, "evil"))
            with self.assertRaises(ConfigError) as caught:
                copy_seed(src, os.path.join(self.tmp, "dst%d" % id(make)))
            self.assertIn("plain file or directory", str(caught.exception))
            os.remove(os.path.join(src, "evil"))
            import shutil
            shutil.rmtree(src)

    def test_a_link_is_never_followed(self):
        src = self.source()
        secret = os.path.join(self.tmp, "secret")
        with open(secret, "w") as handle:
            handle.write("TOPSECRET")
        os.symlink(secret, os.path.join(src, "leak"))
        dst = os.path.join(self.tmp, "dst")
        with self.assertRaises(ConfigError):
            copy_seed(src, dst)
        self.assertFalse(os.path.exists(os.path.join(dst, "leak")))
        os.rename(src, src + "2")
        os.symlink(src + "2", src)  # seed/ itself a link
        with self.assertRaises(ConfigError):
            copy_seed(src, os.path.join(self.tmp, "dst2"))

    def test_the_bounds(self):
        src = self.source()
        with self.assertRaises(ConfigError) as caught:
            copy_seed(src, os.path.join(self.tmp, "d1"), max_entries=2)
        self.assertIn("more than 2 files", str(caught.exception))
        with self.assertRaises(ConfigError) as caught:
            copy_seed(src, os.path.join(self.tmp, "d2"), max_bytes=1)
        self.assertIn("more than 1 bytes", str(caught.exception))
        with self.assertRaises(ConfigError) as caught:
            copy_seed(src, os.path.join(self.tmp, "d3"), max_depth=1)
        self.assertIn("deeper", str(caught.exception))
        copy_seed(src, os.path.join(self.tmp, "d4"))

    def test_a_file_with_another_name_is_refused(self):
        outside = os.path.join(self.tmp, "outside")
        with open(outside, "w") as handle:
            handle.write("secret")
        os.chmod(outside, 0o600)
        src = self.source()
        os.link(outside, os.path.join(src, "linked"))
        with self.assertRaises(ConfigError) as caught:
            copy_seed(src, os.path.join(self.tmp, "dst"))
        self.assertIn("more than one link", str(caught.exception))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "dst", "linked")))
        # both names inside seed/ is just as refused
        src2 = os.path.join(self.tmp, "src2")
        os.makedirs(src2)
        with open(os.path.join(src2, "one"), "w") as handle:
            handle.write("x")
        os.link(os.path.join(src2, "one"), os.path.join(src2, "two"))
        with self.assertRaises(ConfigError):
            copy_seed(src2, os.path.join(self.tmp, "dst2"))

    def test_the_template_check_refuses_a_hard_link_too(self):
        directory = write_template(self.templates, "t")
        outside = os.path.join(self.tmp, "outside")
        with open(outside, "w") as handle:
            handle.write("secret")
        os.link(outside, os.path.join(directory, "seed", "linked"))
        with self.assertRaises(TemplateInvalid) as caught:
            load_template(self.templates, "t")
        self.assertIn("more than one link", str(caught.exception))

    def test_a_copy_refused_part_way_leaves_nothing_behind(self):
        src = self.source()                                   # a.sql and sub/b.sql copy fine ...
        os.symlink("/etc/hosts", os.path.join(src, "zzz"))    # ... then this is refused
        dst = os.path.join(self.tmp, "dst")
        with self.assertRaises(ConfigError):
            copy_seed(src, dst)
        self.assertFalse(os.path.exists(dst))

    def test_the_template_check_uses_the_same_rules(self):
        directory = write_template(self.templates, "t")
        os.mkfifo(os.path.join(directory, "seed", "pipe"))
        with self.assertRaises(TemplateInvalid) as caught:
            within(5, lambda: load_template(self.templates, "t"))
        self.assertIn("plain file or directory", str(caught.exception))


class ConfigTests(unittest.TestCase):
    def test_deploy_user_is_validated(self):
        for bad in ("Bad User", "", "a;b", "UPPER", "x" * 40, "-x"):
            with self.assertRaises(ConfigError, msg=bad):
                Settings.from_env(dict(ENV, SLOTS_DEPLOY_USER=bad))
        self.assertEqual(Settings.from_env(dict(ENV, SLOTS_DEPLOY_USER="deploy_1")).deploy_user, "deploy_1")

    def test_the_placeholder_image_is_required_and_a_plain_reference(self):
        env = dict(ENV)
        del env["SLOTS_PLACEHOLDER_IMAGE"]
        with self.assertRaises(ConfigError):
            Settings.from_env(env)
        for bad in ("traefik/whoami", "$IMG:1", "a b:1", "Whoami:1"):
            with self.assertRaises(ConfigError, msg=bad):
                Settings.from_env(dict(ENV, SLOTS_PLACEHOLDER_IMAGE=bad))
        ok = Settings.from_env(dict(ENV, SLOTS_PLACEHOLDER_IMAGE="traefik/whoami:v1.10.1"))
        self.assertEqual(ok.placeholder_image, "traefik/whoami:v1.10.1")

    def test_the_upstream_host_must_be_a_specific_ipv4_address(self):
        for bad in ("localhost", "upstream.test", "1.2.3", "::1", "fe80::1%eth0", "2001:db8::1", "0.0.0.0",
                    "::", "01.2.3.4", "1.2.3.4:80"):
            with self.assertRaises(ConfigError, msg=bad) as caught:
                Settings.from_env(dict(ENV, SLOTS_UPSTREAM_HOST=bad))
            self.assertIn("IPv4", str(caught.exception))
        for good in ("127.0.0.1", "10.0.0.5", "192.168.1.20"):
            self.assertEqual(Settings.from_env(dict(ENV, SLOTS_UPSTREAM_HOST=good)).upstream_host, good)

    def test_the_placeholder_port_variable_is_a_required_environment_name(self):
        env = dict(ENV)
        del env["SLOTS_PLACEHOLDER_PORT_ENV"]
        with self.assertRaises(ConfigError) as caught:
            Settings.from_env(env)
        self.assertIn("SLOTS_PLACEHOLDER_PORT_ENV", str(caught.exception))
        for bad in ("", "1X", "A-B", "A B", "a=b", "X" * 200, "A\nB"):
            with self.assertRaises(ConfigError, msg=bad):
                Settings.from_env(dict(ENV, SLOTS_PLACEHOLDER_PORT_ENV=bad))
        self.assertEqual(Settings.from_env(dict(ENV, SLOTS_PLACEHOLDER_PORT_ENV="WHOAMI_PORT_NUMBER"))
                         .placeholder_port_env, "WHOAMI_PORT_NUMBER")



class SettingsTests(SupervisorCase):
    def test_deploy_user_is_not_a_template_key(self):
        self.assertTrue(any("unknown key 'deploy_user'" in p for p in TemplateCase.problems(
            self, deploy_user="deploy")))
        self.assertTrue(any("services.db has an unknown key 'deploy_user'" in p for p in TemplateCase.problems(
            self, services={"db": dict(TEMPLATE["services"]["db"], deploy_user="x")})))


class ImageTests(SupervisorCase):
    def test_edges(self):
        for good in ("localhost/x:1", "localhost:5000/x:1", "registry.example.test:65535/a/b:1", "a.b/c:1",
                     "my-reg.example.test/team/app@sha256:" + "0" * 64, "traefik/whoami:v1.10.1"):
            self.assertTrue(is_image_reference(good), good)
        for bad in ("POSTGRES/x:1", "Postgres:1", "registry.example.test:65536/a:1", "registry.example.test:0/a:1",
                    "registry.example.test:123456/a:1", "UPPER.example.test/Path:1", "x", "-x:1", "x:1\n"):
            self.assertFalse(is_image_reference(bad), bad)


class NeedsAndNewKeysTests(TemplateCase):
    def services(self, **extra):
        base = {"db": {"image": "postgres:18", "healthcheck": {"test": ["CMD", "true"]}},
                "web": {"image": "x:1", "needs": ["db"]}}
        for key, value in extra.items():
            base[key] = value
        return {"services": base, "database": GONE, "seed": False}

    def write(self, **kw):
        data = self.services(**kw)
        seed = data.pop("seed")
        write_template(self.templates, "t", seed=seed, **data)
        return load_template(self.templates, "t")

    def test_needs_become_a_wait_for_healthy(self):
        template = self.write()
        self.assertEqual(template.services[1].needs, ("db",))
        from slots.compose import compose_data
        data = compose_data(template, {"app": 1, "db": 2, "web": 3}, "10.0.0.1", "/w", "p.test/a:1", "PORT_VAR", {})
        self.assertEqual(data["services"]["web"]["depends_on"], {"db": {"condition": "service_healthy"}})
        self.assertNotIn("depends_on", data["services"]["db"])

    def test_needs_refusals(self):
        cases = {
            "services.web.needs names 'ghost', which is not a service": {"web": {"image": "x:1", "needs": ["ghost"]}},
            "services.web.needs names the service itself": {"web": {"image": "x:1", "needs": ["web"]}},
            "names 'app'; the app is written by the supervisor and cannot be needed": {"web": {"image": "x:1", "needs": ["app"]}},
            "which has no healthcheck": {"db": {"image": "p:1"}, "web": {"image": "x:1", "needs": ["db"]}},
            "which has no healthcheck (or one that is NONE)": {"db": {"image": "p:1", "healthcheck": {"test": ["NONE"]}},
                                                              "web": {"image": "x:1", "needs": ["db"]}},
            "names a service twice": {"db": {"image": "p:1", "healthcheck": {"test": ["CMD", "t"]}},
                                      "web": {"image": "x:1", "needs": ["db", "db"]}},
            "services.web.needs must be a list": {"web": {"image": "x:1", "needs": "db"}},
        }
        for needle, services in cases.items():
            self.refused({"services": services, "database": GONE}, needle)

    def test_a_circle(self):
        def check():
            return {"test": ["CMD", "t"]}
        services = {"a": {"image": "x:1", "healthcheck": check(), "needs": ["b"]},
                    "b": {"image": "x:1", "healthcheck": check(), "needs": ["c"]},
                    "c": {"image": "x:1", "healthcheck": check(), "needs": ["a"]}}
        self.refused({"services": services, "database": GONE}, "needs form a circle: ")
        self.assertTrue(any("a -> b -> c -> a" in p or "b -> c -> a -> b" in p or "c -> a -> b -> c" in p
                            for p in self.problems(services=services, database=GONE)))

    def test_command_shm_size_tmpfs(self):
        template = self.write(extra={"image": "x:1", "command": ["run", "--flag", "$X"], "shm_size": "256m",
                                     "tmpfs": ["/tmp", "/run/x"]})
        extra = [s for s in template.services if s.name == "extra"][0]
        self.assertEqual((extra.command, extra.shm_size, extra.tmpfs), (("run", "--flag", "$X"), "256m",
                                                                         ("/tmp", "/run/x")))
        from slots.compose import compose_data
        data = compose_data(template, {"app": 1, "db": 2, "web": 3, "extra": 4}, "10.0.0.1", "/w", "p.test/a:1", "PORT_VAR", {})
        self.assertEqual(data["services"]["extra"]["command"], ["run", "--flag", "$$X"])
        self.assertEqual((data["services"]["extra"]["shm_size"], data["services"]["extra"]["tmpfs"]),
                         ("256m", ["/tmp", "/run/x"]))

    def test_command_refusals(self):
        for bad in ("run it", [], [1], ["a\x00b"], ["x"] * 65, None):
            self.refused(self.service(command=bad), "services.db.command must be a list of 1 to 64 strings")

    def test_shm_size_refusals(self):
        for bad in ("0m", "2gb", "256", "m", "-1m", "3g", "2049m", 256, None, "1.5g", "256 m", "99999999999b"):
            self.refused(self.service(shm_size=bad), "services.db.shm_size must be a size")
        for good in ("1b", "64k", "256m", "2g", "2048m"):
            write_template(self.templates, "t", **self.service(shm_size=good))
            load_template(self.templates, "t")

    def test_tmpfs_refusals(self):
        for bad in ("/tmp", ["tmp"], ["/tmp:rw"], ["/tmp", "/tmp"], ["/a", "/a/b"], ["/proc"], [5], ["/x,size=1g"]):
            self.refused(self.service(tmpfs=bad), "services.db.tmpfs")
        self.refused(self.service(tmpfs=["/var/lib/postgresql/data"]), "services.db.tmpfs has")
        self.refused(self.service(tmpfs=["/seed"]), "services.db.seed.mount /seed overlaps a data or tmpfs path")

    def test_depends_on_is_not_a_key(self):
        self.refused(self.service(depends_on=["x"]), "services.db has an unknown key 'depends_on'")


class SentenceTests(TemplateCase):
    def test_quoted_numbers_say_so(self):
        self.refused(dict(TEMPLATE, version="1"), "a number is written without quotes")
        self.refused(dict(TEMPLATE, slots="2"), "slots must be a whole number above zero and at most 1000, got '2'; a number")
        self.refused(self.service(port="5432"), "services.db.port must be a whole number from 1 to 65535, got '5432'; a number")
        self.refused(self.service(healthcheck={"test": ["NONE"], "retries": "3"}), "a number is written without quotes")

    def test_a_port_name_of_a_service_without_a_port(self):
        services = {"redis": {"image": "redis:7"}}
        self.refused({"services": services, "database": "r://{host}:{port_redis}"},
                     "database uses {port_redis}, but the service redis has no port; add `port:` to that service")

    def test_a_service_named_app_reports_once(self):
        problems = self.problems(services={"app": {"image": "x"}}, database=GONE, seed=False)
        self.assertEqual(problems, ["a service named app is refused: the supervisor writes the app service itself"])

    def test_a_refused_service_name_is_not_a_placeholder(self):
        problems = self.problems(services={"Bad": {"image": "x:1", "port": 80}}, database="x://{port_nope}", seed=False)
        text = " ".join(problems)
        self.assertIn("the placeholders are {host}, {port_app}, {slot}", text)
        self.assertNotIn("port_Bad", text)

    def test_health_check_values_are_bounded(self):
        for key, value in (("interval", "61s"), ("interval", "2m"), ("timeout", "2m"), ("start_period", "301s"),
                           ("start_period", "1h"), ("interval", "1h")):
            self.refused(self.service(healthcheck={"test": ["NONE"], key: value}), "services.db.healthcheck.%s must be at most" % key)
        write_template(self.templates, "t", **self.service(healthcheck={
            "test": ["CMD", "t"], "interval": "10s", "timeout": "10s", "start_period": "300s", "retries": 10}))
        load_template(self.templates, "t")

    def test_a_zero_interval_or_timeout_is_refused_because_docker_reads_it_as_30_seconds(self):
        for key in ("interval", "timeout"):
            for zero in ("0s", "0ms", "0m", "0h"):
                self.refused(self.service(healthcheck={"test": ["CMD", "t"], key: zero, "retries": 1000}),
                             "services.db.healthcheck.%s must not be zero" % key)
        write_template(self.templates, "t", **self.service(healthcheck={"test": ["CMD", "t"], "start_period": "0s"}))
        load_template(self.templates, "t")  # a zero start_period is real: no start period

    def test_the_wait_counts_the_timeout_and_the_defaults(self):
        hc = {"test": ["CMD", "t"]}
        self.refused(self.service(healthcheck=dict(hc, interval="1s", timeout="60s", retries=600)),
                     "would wait up to 36600 seconds")
        self.refused(self.service(healthcheck=dict(hc, interval="1s", retries=600)), "would wait up to 18600 seconds")
        self.refused(self.service(healthcheck=dict(hc, interval="2s", retries=1000)), "would wait up to 32000 seconds")
        # compose's defaults (30 s interval, 30 s timeout) are what a left-out value counts as
        self.refused(self.service(healthcheck=dict(hc, retries=11)), "would wait up to 660 seconds")
        write_template(self.templates, "t", **self.service(healthcheck=dict(hc, interval="2s", timeout="3s", retries=30)))
        load_template(self.templates, "t")
        write_template(self.templates, "t", **self.service(healthcheck=dict(hc, retries=10)))
        load_template(self.templates, "t")  # 10 x (30 + 30) = 600: the bound, the default command timeout
        write_template(self.templates, "t", **self.service(healthcheck=dict(hc, start_period="60s", retries=9)))
        load_template(self.templates, "t")  # 60 + 9 x 60 = 600

    def test_the_worst_accepted_wait_is_no_more_than_the_default_command_timeout(self):
        from slots.config import DEFAULT_COMMAND_TIMEOUT_SECONDS
        from slots.templates import MAX_HEALTH_WAIT
        self.assertLessEqual(MAX_HEALTH_WAIT, DEFAULT_COMMAND_TIMEOUT_SECONDS)

    def test_the_demo_still_loads(self):
        from test_template import DEMO
        load_template(DEMO, "demo")


class LimitTests(TemplateCase):
    def test_env_and_environment_limits(self):
        self.refused(dict(TEMPLATE, env={"K%d" % n if False else "K" + "A" * (n % 5) + str(n): "x" for n in range(65)}),
                     "env has more than 64 entries")
        self.refused(self.service(environment={"E%d" % n: "x" for n in range(129)}),
                     "services.db.environment has more than 128 entries")
        write_template(self.templates, "t", env={"K%d" % n: "x" for n in range(64)})
        load_template(self.templates, "t")
        for value in ("x" * 4097, "\u00e9" * 4097):
            self.refused(dict(TEMPLATE, env={"X": value}), "env.X value must be one line")
            self.refused(self.service(environment={"E": value}), "services.db.environment.E value must be one line")
        write_template(self.templates, "t", env={"X": "x" * 4096})
        load_template(self.templates, "t")

    def test_the_other_limits(self):
        self.refused(self.service(data=["/d%d" % n for n in range(17)]), "services.db.data must be a list of at most 16")
        self.refused(self.service(tmpfs=["/t%d" % n for n in range(17)]), "services.db.tmpfs must be a list of at most 16")
        self.refused(self.service(command=["x"] * 65), "services.db.command must be a list of 1 to 64")


class ExpansionBoundTests(TemplateCase):
    """What a template can make the supervisor write is bounded AFTER the placeholders are filled in."""

    def test_a_value_is_bounded_after_expansion(self):
        # 400 x "{slot_url}" is 4,000 characters written, up to ~105,000 once filled in.
        self.refused(dict(TEMPLATE, env={"X": "{slot_url}" * 400}), "env.X value is up to ", "after the placeholders")
        self.refused(self.service(environment={"E": "{slot_host}" * 100}),
                     "services.db.environment.E value is up to ")
        write_template(self.templates, "t", env={"X": "{slot_url}" * 15})  # 15 x 262 = 3930
        load_template(self.templates, "t")

    def test_the_whole_env_is_bounded_after_expansion(self):
        env = {"K%d" % n: "{slot_url}" * 10 for n in range(10)}            # 10 x 2,620 > 16 KiB
        self.refused(dict(TEMPLATE, env=env), "env is up to ", "16384")
        write_template(self.templates, "t", env={"K%d" % n: "x" * 4000 for n in range(4)})
        load_template(self.templates, "t")
        self.refused(dict(TEMPLATE, env={"K%d" % n: "x" * 4000 for n in range(5)}), "env is up to ")

    def test_all_environment_together_is_bounded_after_expansion(self):
        services = {"s%d" % n: {"image": "x:1", "environment": {"E%d" % m: "{slot_url}" * 10 for m in range(5)}}
                    for n in range(6)}                                        # 6 x 5 x 2,620 > 64 KiB
        self.refused({"services": services, "database": GONE}, "environment of all the services is up to ", "65536")

    def test_the_sixty_kilobyte_template_of_the_report_is_refused(self):
        values = "".join("    K%d: '%s'\n" % (n, "{slot_url}" * 40) for n in range(60))
        text = "version: 1\nslots: 1\napp: {internal_port: 80, health_path: /}\nenv:\n%s" % values
        self.assertLess(len(text), 64 * 1024)
        write_raw(self.templates, "t", text, seed=False)
        with self.assertRaises(TemplateInvalid):
            load_template(self.templates, "t")


class NeverCrashOnAPlaceholderTests(SupervisorCase):
    VALUES = {"slot": "a-1", "slot_host": "a-1.h.test", "slot_url": "https://a-1.h.test/"}

    def test_filling_in_a_value_that_slipped_through_is_a_loud_config_error_not_a_key_error(self):
        from slots.templates import expand_braces
        for text in ("{host}", "{", "}", "a{b", "{slot", "{}", "{port_db}", "{slot.__class__}"):
            with self.assertRaises(ConfigError, msg=text) as caught:
                expand_braces(text, self.VALUES)
            self.assertIn("cannot be filled in", str(caught.exception))

    def test_a_start_from_a_template_with_a_bad_placeholder_fails_loudly_and_starts_nothing(self):
        import dataclasses
        from unittest import mock
        from slots import supervisor as supervisor_module
        write_template(self.templates, "alpha")
        template = load_template(self.templates, "alpha")
        for bad in (dataclasses.replace(template, env={"X": "{host}"}),
                    dataclasses.replace(template, env={"X": "{"})):
            with mock.patch.object(supervisor_module, "load_template", return_value=bad):
                with self.assertRaises(ConfigError):
                    self.supervisor.request("alpha", "T-1", "a")
            self.assertEqual(self.runtime.projects, {})


class LoadRefusesBracesTests(TemplateCase):
    """A lone brace is a refusal at LOAD, with its own sentence, not a ConfigError later at a start."""

    def test_each_form_is_refused_at_load_in_env_and_in_environment(self):
        for value, sentence in (("{", "a single {"), ("}", "a single }"), ("a{b", "a single {"), ("x}", "a single }"),
                                ("{{x}", "a single }"), ("{x}}", "a single }")):
            problems = self.problems(env={"X": value})
            self.assertTrue(any("env.X has " in p and sentence in p for p in problems), (value, problems))
            problems = self.problems(**self.service(environment={"E": value}))
            self.assertTrue(any("services.db.environment.E has " in p and sentence in p for p in problems),
                            (value, problems))
        self.assertEqual(self.supervisor.list()["slots"], [])    # and nothing was started along the way

    def test_balanced_literal_braces_are_fine(self):
        for value in ("{{", "}}", "{{x}}", "a{{b}}c"):
            write_template(self.templates, "t", env={"X": value})
            load_template(self.templates, "t")


class ServiceCommandTests(TemplateCase):
    def test_a_service_command_may_begin_with_a_dash_unlike_a_seed_command(self):
        # an image with an entrypoint takes only flags
        write_template(self.templates, "t", **self.service(command=["-c", "fsync=off"]))
        self.assertEqual(load_template(self.templates, "t").services[0].command, ("-c", "fsync=off"))
        self.refused(self.service(seed={"mount": "/seed", "command": ["-c", "x"]}), "must not begin with '-'")
