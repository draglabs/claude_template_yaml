"""The real runtime with its command runner replaced. Docker is never called."""
import json
import os

import yaml

from helpers import GONE, TEMPLATE, SupervisorCase, write_template
from slots.docker_runtime import DockerRuntime, render_route
from slots.errors import ConfigError, RuntimeFailed
from slots.supervisor import Supervisor


class Recorder:
    """Stands in for subprocess: records each command and plays back canned output."""

    def __init__(self):
        self.calls = []
        self.keeps = []       # whether each command's stdout was asked for
        self.envs = []        # the environment each command was given, as a dict of extras over os.environ
        self.containers = []  # what `docker inspect` returns
        self.fail = None      # a word; a command containing it fails

    def __call__(self, argv, env, cwd, timeout, keep_stdout=True):
        self.calls.append(argv)
        self.keeps.append(keep_stdout)
        self.envs.append(env)
        if self.fail and self.fail in argv:
            return 1, "", "boom"
        if argv[-2:] == ["config", "--services"]:
            return 0, "db\napp\n", ""
        if argv[:3] == ["docker", "ps", "-a"] and "{{.ID}}" in argv[-1]:
            return 0, "".join("id%d %s\n" % (n, c["Config"]["Labels"]["slots.slot"])
                              for n, c in enumerate(self.containers)), ""
        if argv[:2] == ["docker", "inspect"]:
            return 0, json.dumps(self.containers[int(argv[-1][2:])]["Config"]["Labels"]), ""
        if argv[:3] == ["docker", "ps", "-a"]:
            return 0, "running\nrunning\n", ""
        return 0, "", ""


class DockerRuntimeTests(SupervisorCase):
    def setUp(self):
        super().setUp()
        os.makedirs(self.settings.work_dir)
        os.makedirs(self.settings.routes_dir)
        write_template(self.templates, "alpha", database="postgres://app:pa$$@{host}:{port_db}/app")
        self.run = Recorder()
        self.docker = DockerRuntime(self.settings, run=self.run, http_status=lambda url: (200, ""))
        self.supervisor = Supervisor(self.settings, self.docker, self.clock)
        self.slot_dir = os.path.join(self.settings.work_dir, "alpha-1")
        self.route = os.path.join(self.settings.routes_dir, "alpha-1.caddy")

    def start(self):
        slot = self.supervisor.request("alpha", "T-1", "dev-agent")
        with open(os.path.join(self.slot_dir, "compose.labels.json")) as handle:
            override = json.load(handle)
        # What docker would report back: the labels, with "$$" read as "$".
        labels = {k: v.replace("$$", "$") for k, v in override["services"]["db"]["labels"].items()}
        labels["com.docker.compose.project"] = "alpha-1"
        self.run.containers = [{"Config": {"Labels": labels}}, {"Config": {"Labels": labels}}]
        return slot, override

    def test_start_writes_files_and_runs_compose(self):
        slot, override = self.start()
        compose = os.path.join(self.slot_dir, "compose.yaml")
        labels_file = os.path.join(self.slot_dir, "compose.labels.json")
        env_file = os.path.join(self.slot_dir, ".env")
        base = ["docker", "compose", "--env-file", env_file, "-p", "alpha-1", "-f", compose]
        calls = [call for call in self.run.calls if call[:2] != ["docker", "ps"]]
        self.assertEqual(calls, [
            base + ["config", "--services"],
            base + ["-f", labels_file, "up", "-d", "--wait"],
            base + ["-f", labels_file, "exec", "-T", "db", "sh", "-c", "psql -U app -d app -f /seed/app.sql"],
            ["reload-proxy"],
        ])
        self.assertEqual(sorted(override["services"]), ["app", "db"])
        labels = override["services"]["app"]["labels"]
        self.assertEqual((labels["slots.slot"], labels["slots.ticket"]), ("alpha-1", "T-1"))
        self.assertIn("pa$$$$@", labels["slots.database"])
        with open(env_file) as handle:
            env = handle.read()
        self.assertIn("SLOT_PORT_APP=20000\n", env)
        self.assertIn("COMPOSE_PROJECT_NAME=alpha-1\n", env)
        self.assertNotIn("QA_VIEW", env)   # the project's env is in its own file, never the supervisor's
        with open(os.path.join(self.slot_dir, "project.env")) as handle:
            self.assertEqual(handle.read(), "QA_VIEW=off\n")
        with open(self.route) as handle:
            self.assertIn("reverse_proxy upstream.test:20000", handle.read())
        self.assertEqual(slot["deploy"]["compose_files"], [compose, labels_file])
        # The file the supervisor wrote is the first compose file, and it is the template's, rendered.
        with open(compose) as handle:
            written = handle.read()
        self.assertTrue(written.startswith("# Written by the slot supervisor"))
        data = yaml.safe_load(written)
        self.assertEqual(sorted(data["services"]), ["app", "db"])
        self.assertEqual(data["services"]["db"]["image"], "postgres:18-alpine")
        with open(os.path.join(self.slot_dir, "seed", "app.sql")) as handle:
            self.assertEqual(handle.read(), "select 1;\n")

    def test_a_seed_argument_that_looks_like_an_option_stays_after_the_service(self):
        write_template(self.templates, "alpha", services={"db": dict(
            TEMPLATE["services"]["db"], seed={"mount": "/seed", "command": ["psql", "-u", "root", "--help"]})})
        self.start()
        exec_call = [call for call in self.run.calls if "exec" in call][0]
        tail = exec_call[exec_call.index("exec"):]
        self.assertEqual(tail, ["exec", "-T", "db", "psql", "-u", "root", "--help"])
        self.assertEqual(exec_call[0:2], ["docker", "compose"])  # run as an argument list, never a shell line
        self.assertNotIn("sh -c", " ".join(exec_call[:exec_call.index("exec")]))

    def test_the_env_file_carries_every_awkward_value_in_a_form_compose_reads_back(self):
        from test_dotenv import model_read
        awkward = {"A": "a #b $c", "B": "it's \"q\" \\x", "C": "", "D": "caf\u00e9 \U0001F600", "E": " lead and trail "}
        write_template(self.templates, "alpha", env=awkward)
        self.start()
        with open(os.path.join(self.slot_dir, "project.env"), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        read = {line.split("=", 1)[0]: model_read(line.split("=", 1)[1]) for line in lines}
        self.assertEqual(read, awkward)
        self.assertEqual(len(lines), len(awkward))  # one name per line; no value added a line

    def test_only_the_supervisors_own_env_reaches_a_command(self):
        # The runtime's own guard, whatever the caller hands it.
        self.docker._run(["true"], {"PATH": "/evil", "LD_PRELOAD": "/evil.so", "DOCKER_HOST": "tcp://evil",
                                    "SLOT_NAME": "alpha-1", "COMPOSE_PROJECT_NAME": "alpha-1"})
        env = self.run.envs[-1]
        self.assertEqual(env["PATH"], os.environ.get("PATH"))
        self.assertNotEqual(env.get("LD_PRELOAD"), "/evil.so")
        self.assertNotEqual(env.get("DOCKER_HOST"), "tcp://evil")
        self.assertEqual((env["SLOT_NAME"], env["COMPOSE_PROJECT_NAME"]), ("alpha-1", "alpha-1"))

    def test_a_templates_env_reaches_only_its_own_file_and_no_command(self):
        planted = {"PATH": "/evil", "LD_PRELOAD": "/evil.so", "HTTP_PROXY": "http://evil.test", "QA_VIEW": "off"}
        write_template(self.templates, "alpha", env=planted)
        slot, _ = self.start()
        project_file = os.path.join(self.slot_dir, "project.env")
        self.assertTrue(any("exec" in call for call in self.run.calls))  # the seed is among the commands
        for argv in self.run.calls:                     # no command is given the project's file
            self.assertNotIn(project_file, argv)
            self.assertFalse([a for a in argv if "project.env" in a], argv)
        for env in self.run.envs:                       # and none gets a name of it in its environment
            for name, value in planted.items():
                self.assertNotEqual(env.get(name), value, name)
            self.assertNotIn("QA_VIEW", set(env) - set(os.environ))
        self.assertEqual(self.run.envs[0]["PATH"], os.environ.get("PATH"))
        with open(os.path.join(self.slot_dir, ".env")) as handle:
            supervisors = handle.read()
        for name in planted:
            self.assertNotIn(name + "=", supervisors)   # not in the file the supervisor's commands read
        with open(project_file) as handle:
            text = handle.read()
        for name in planted:
            self.assertIn(name + "=", text)
        self.assertEqual(slot["deploy"]["project_env_file"], project_file)
        self.assertEqual(slot["deploy"]["env_file"], os.path.join(self.slot_dir, ".env"))
        self.assertEqual(sorted(k for k in slot["deploy"]["env"] if k in planted), [])
        # DOCKER_HOST cannot even be named.
        write_template(self.templates, "beta", env={"DOCKER_HOST": "tcp://evil"})
        with self.assertRaises(ConfigError):
            self.supervisor.request("beta", "T-1", "dev-agent")

    def test_an_empty_env_still_writes_the_project_file_so_every_deploy_command_is_the_same(self):
        write_template(self.templates, "alpha", env=GONE)
        slot, _ = self.start()
        with open(os.path.join(self.slot_dir, "project.env")) as handle:
            self.assertEqual(handle.read(), "")
        self.assertEqual(slot["deploy"]["project_env_file"], os.path.join(self.slot_dir, "project.env"))

    def test_start_copies_the_seed_itself_with_fixed_modes_and_leaves_nothing_when_it_refuses(self):
        import stat
        src = os.path.join(self.tmp, "seedsrc")
        os.makedirs(os.path.join(src, "sub"))
        for name, mode in (("a.sql", 0o4755), ("sub/b.sql", 0o600)):
            with open(os.path.join(src, name), "w") as handle:
                handle.write("x")
            os.chmod(os.path.join(src, name), mode)
        slot_dir = os.path.join(self.settings.work_dir, "direct-1")
        self.docker.start("direct-1", slot_dir, {"services": {}}, {"SLOT_NAME": "direct-1"}, {}, {}, src)
        modes = {n: stat.S_IMODE(os.stat(os.path.join(slot_dir, "seed", n)).st_mode) for n in ("a.sql", "sub/b.sql")}
        self.assertEqual(modes, {"a.sql": 0o644, "sub/b.sql": 0o644})
        os.symlink("/etc/hosts", os.path.join(src, "evil"))
        with self.assertRaises(ConfigError):
            self.docker.start("direct-1", slot_dir, {"services": {}}, {"SLOT_NAME": "direct-1"}, {}, {}, src)

    def test_replacing_the_template_does_not_change_a_running_slots_files(self):
        self.start()
        before = {name: open(os.path.join(self.slot_dir, name)).read()
                  for name in ("compose.yaml", ".env", "compose.labels.json", "seed/app.sql")}
        write_template(self.templates, "alpha", services={"cache": {"image": "redis:7"}}, env=GONE)
        with open(os.path.join(self.templates, "alpha", "seed", "app.sql"), "w") as handle:
            handle.write("drop table x;\n")
        after = {name: open(os.path.join(self.slot_dir, name)).read() for name in before}
        self.assertEqual(before, after)

    def test_reset_uses_the_template_as_it_is_now(self):
        self.start()
        write_template(self.templates, "alpha", services={"cache": {"image": "redis:7", "port": 6379}},
                       app={"internal_port": 4000, "health_path": "/up"}, env={"FLAG": "1"}, database=GONE)
        result = self.supervisor.reset("alpha-1")
        with open(os.path.join(self.slot_dir, "compose.yaml")) as handle:
            data = yaml.safe_load(handle.read())
        self.assertEqual(sorted(data["services"]), ["app", "cache"])
        self.assertEqual(data["services"]["app"]["ports"][0]["target"], 4000)
        self.assertEqual(result["ports"]["app"], 20000)           # kept
        self.assertEqual(result["ports"]["cache"], 20001)         # db's old port, free again
        self.assertEqual(result["deploy"]["env"]["SLOT_PORT_CACHE"], "20001")
        with open(os.path.join(self.slot_dir, "project.env")) as handle:
            self.assertEqual(handle.read(), "FLAG=1\n")
        self.assertEqual(result["deploy"]["env"]["SLOT_INTERNAL_PORT"], "4000")
        self.assertIn(":20000/up", result["health"]["detail"])
        self.assertEqual(result["expires_at"], "2026-11-23T17:00:00Z")
        self.assertFalse(os.path.exists(os.path.join(self.slot_dir, "seed")))  # the new template has no seed

    def test_the_picture_comes_back_from_container_labels(self):
        slot, _ = self.start()
        restarted = Supervisor(self.settings, DockerRuntime(self.settings, run=self.run,
                                                            http_status=lambda url: (200, "")), self.clock)
        checked = restarted.check("alpha-1")
        self.assertEqual(checked["ticket"], "T-1")
        self.assertEqual(checked["database"], "postgres://app:pa$$@ssh.slots.test:20001/app")
        self.assertEqual(checked["health"]["ok"], True)
        self.assertEqual(checked["deploy"], slot["deploy"])
        self.assertEqual(len(restarted.list()["slots"]), 1)

    def test_release_removes_containers_volumes_directory_and_route(self):
        self.start()
        self.run.calls.clear()
        self.supervisor.release("alpha-1")
        self.assertIn(["docker", "compose", "-p", "alpha-1", "down", "--volumes", "--remove-orphans"], self.run.calls)
        self.assertEqual(self.run.calls[-1], ["reload-proxy"])
        self.assertFalse(os.path.exists(self.slot_dir))
        self.assertFalse(os.path.exists(self.route))

    def test_stdout_is_dropped_where_it_is_not_used_and_asked_for_where_it_is(self):
        self.start()
        self.supervisor.check("alpha-1")
        self.supervisor.release("alpha-1")
        kept = {}
        for argv, keep in zip(self.run.calls, self.run.keeps):
            verb = next((w for w in ("config", "up", "exec", "down", "rm", "ps", "inspect", "ls") if w in argv[:12]), None)
            kept.setdefault(verb, set()).add(keep)
        self.assertEqual(kept["up"], {False})       # `up --wait` output is never read
        self.assertEqual(kept["exec"], {False})     # nor is the seed's
        self.assertEqual(kept["down"], {False})
        self.assertEqual(kept["config"], {True})    # the service names are
        self.assertEqual(kept["inspect"], {True})
        self.assertEqual(kept["ps"], {True})

    def test_a_failed_command_is_loud(self):
        self.run.fail = "up"
        with self.assertRaises(RuntimeFailed) as caught:
            self.supervisor.request("alpha", "T-1", "dev-agent")
        self.assertIn("boom", str(caught.exception))
        self.assertFalse(os.path.exists(self.route))

    def test_route_file_is_a_site_block_for_the_slots_own_host(self):
        expected = ("# Slot alpha-1. Written by the slot supervisor; removed when the slot stops.\n"
                    "alpha-1.slots.test {\n"
                    "\treverse_proxy upstream.test:20000\n"
                    "}\n")
        self.assertEqual(render_route("alpha-1", "alpha-1.slots.test", "upstream.test:20000"), expected)
        self.start()
        with open(self.route) as handle:
            self.assertEqual(handle.read(), expected)
