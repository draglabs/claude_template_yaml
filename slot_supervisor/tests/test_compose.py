"""The compose file the supervisor writes: built from checked data, with nothing a template can add to it."""
import os

import yaml

from helpers import GONE, TEMPLATE, SupervisorCase, write_template
from slots.compose import compose_data, render_compose
from slots.errors import ConfigError, ProjectCapReached, TemplateInvalid
from slots.templates import load_template

PORTS = {"app": 20000, "db": 20001}
SLOT_DIR = "/srv/slots/work/alpha-1"
VALUES = {"slot": "alpha-1", "slot_host": "alpha-1.slots.test", "slot_url": "https://alpha-1.slots.test/"}
SERVICE_KEYS_THE_SUPERVISOR_WRITES = {"image", "command", "environment", "depends_on", "shm_size", "tmpfs", "ports",
                                      "healthcheck", "volumes"}


class ComposeCase(SupervisorCase):
    def written(self, project="alpha", ports=PORTS, **changes):
        write_template(self.templates, project, **changes)
        text = render_compose(compose_data(load_template(self.templates, project), ports, "10.0.0.5", SLOT_DIR,
                                           "placeholder.test/app:1", "PLACEHOLDER_PORT", VALUES))
        return text, yaml.safe_load(text)


class ShapeTests(ComposeCase):
    def test_one_service_per_entry_and_an_app_of_its_own(self):
        text, data = self.written()
        self.assertEqual(list(data), ["services", "volumes"])
        self.assertEqual(list(data["services"]), ["app", "db"])
        app = data["services"]["app"]
        self.assertEqual(app["image"], "placeholder.test/app:1")  # the server's setting
        self.assertEqual(app["ports"], [{"target": 3000, "published": "20000", "host_ip": "10.0.0.5",
                                         "protocol": "tcp"}])
        self.assertEqual(app["environment"], {"PLACEHOLDER_PORT": "3000"})  # it answers on the app's own port
        self.assertNotIn("command", app)      # a deploy's compose file is merged over this service
        self.assertNotIn("entrypoint", app)
        db = data["services"]["db"]
        self.assertEqual(db["image"], "postgres:18-alpine")
        self.assertEqual(db["environment"]["POSTGRES_DB"], "app")
        self.assertEqual(db["ports"], [{"target": 5432, "published": "20001", "host_ip": "10.0.0.5",
                                        "protocol": "tcp"}])
        self.assertEqual(db["healthcheck"]["retries"], 30)
        self.assertEqual(db["volumes"], [
            {"type": "volume", "source": "db_data1", "target": "/var/lib/postgresql/data"},
            {"type": "bind", "source": SLOT_DIR + "/seed", "target": "/seed", "read_only": True}])
        self.assertEqual(data["volumes"], {"db_data1": {}})

    def test_port_names_are_app_plus_every_service_with_a_port(self):
        services = {"db": {"image": "postgres:18", "port": 5432}, "cache": {"image": "redis:7"},
                    "mail": {"image": "mailhog:1", "port": 8025}}
        write_template(self.templates, "alpha", services=services, database=GONE, seed=False)
        template = load_template(self.templates, "alpha")
        self.assertEqual(template.ports, ["app", "db", "mail"])
        slot = self.supervisor.request("alpha", "T-1", "a")
        self.assertEqual(list(slot["ports"]), ["app", "db", "mail"])
        self.assertEqual(slot["deploy"]["env"]["SLOT_PORT_MAIL"], "20002")
        self.assertNotIn("SLOT_PORT_CACHE", slot["deploy"]["env"])
        compose = self.runtime.projects["alpha-1"]["compose"]
        self.assertNotIn("ports", compose["services"]["cache"])

    def test_no_data_no_seed_no_volumes(self):
        _, data = self.written(services={"cache": {"image": "redis:7"}}, database=GONE, seed=False)
        self.assertEqual(list(data), ["services"])
        self.assertEqual(data["services"]["cache"], {"image": "redis:7"})

    def test_the_file_says_who_wrote_it(self):
        text, _ = self.written()
        self.assertTrue(text.startswith("# Written by the slot supervisor"))

    def test_every_string_is_quoted(self):
        text, _ = self.written(services={"x": {"image": "x:1", "environment": {"MODE": "off", "N": "1.5", "Y": "yes"}}},
                               database=GONE, seed=False)
        self.assertIn('"MODE": "off"', text)
        self.assertIn('"N": "1.5"', text)
        self.assertIn('"Y": "yes"', text)


class NothingAddedTests(ComposeCase):
    HOSTILE_KEYS = ["volumes", "ports", "networks", "network_mode", "privileged", "cap_add", "devices", "pid",
                    "ipc", "extra_hosts", "volumes_from", "entrypoint", "user", "build", "labels",
                    "env_file", "security_opt", "userns_mode", "sysctls", "depends_on", "links", "extends"]

    def test_a_template_cannot_name_any_of_them(self):
        for key in self.HOSTILE_KEYS:
            write_template(self.templates, "alpha", services={"db": {"image": "postgres:18", key: ["/etc:/host"]}},
                           database=GONE, seed=False)
            with self.assertRaises(TemplateInvalid, msg=key) as caught:
                load_template(self.templates, "alpha")
            self.assertTrue(any("services.db has an unknown key" in p for p in caught.exception.problems), key)
        for key in ("networks", "volumes", "configs", "secrets", "name", "x-anything", "ports"):
            write_template(self.templates, "alpha", **{key: {"x": {}}})
            with self.assertRaises(TemplateInvalid, msg=key):
                load_template(self.templates, "alpha")

    def test_the_written_file_holds_only_what_the_supervisor_writes(self):
        hostile = {"image": "postgres:18", "port": 5432, "data": ["/etc", "/var/run/docker.sock", "/root/.ssh"],
                   "environment": {"A": "/etc:/host:rw", "B": "../../x", "C": "network_mode: host"},
                   "healthcheck": {"test": ["CMD", "sh", "-c", "cat /host"]}}
        _, data = self.written(services={"db": hostile}, database=GONE, seed=False)
        self.assertEqual(set(data), {"services", "volumes"})  # no networks, nothing else at the top
        for name, service in data["services"].items():
            self.assertLessEqual(set(service), SERVICE_KEYS_THE_SUPERVISOR_WRITES, name)
        mounts = [m for s in data["services"].values() for m in s.get("volumes", [])]
        self.assertEqual([m["type"] for m in mounts], ["volume"] * 3)  # no bind at all
        # A data path is the container side of a volume of the slot, never a host path.
        self.assertEqual([m["source"] for m in mounts], ["db_data1", "db_data2", "db_data3"])
        self.assertEqual([m["target"] for m in mounts], ["/etc", "/var/run/docker.sock", "/root/.ssh"])

    def test_the_seed_mount_is_the_slots_own_copy_read_only(self):
        _, data = self.written()
        binds = [m for s in data["services"].values() for m in s.get("volumes", []) if m["type"] == "bind"]
        self.assertEqual(binds, [{"type": "bind", "source": SLOT_DIR + "/seed", "target": "/seed", "read_only": True}])

    def test_every_published_port_is_the_slots_own_on_the_upstream_host(self):
        services = {"db": {"image": "postgres:18", "port": 5432}, "web": {"image": "nginx:1", "port": 80}}
        _, data = self.written(services=services, database=GONE, seed=False,
                               ports={"app": 20000, "db": 20001, "web": 20002})
        published = [(p["host_ip"], p["published"]) for s in data["services"].values() for p in s.get("ports", [])]
        self.assertEqual(published, [("10.0.0.5", "20000"), ("10.0.0.5", "20001"), ("10.0.0.5", "20002")])

    def test_a_dollar_is_written_as_two_so_compose_never_expands_it(self):
        text, data = self.written(services={"db": {
            "image": "postgres:18", "environment": {"A": "$HOME", "B": "${{SECRET}}", "C": "$$", "D": "p$$w$d"},
            "healthcheck": {"test": ["CMD-SHELL", "pg_isready -U $POSTGRES_USER"]}}}, database=GONE, seed=False)
        env = data["services"]["db"]["environment"]
        self.assertEqual(env, {"A": "$$HOME", "B": "$${SECRET}", "C": "$$$$", "D": "p$$$$w$$d"})
        self.assertEqual(data["services"]["db"]["healthcheck"]["test"][1], "pg_isready -U $$POSTGRES_USER")
        # Every "$" in the whole file is half of a "$$" pair.
        self.assertNotIn("$", text.replace("$$", ""))

    def test_a_dollar_in_an_image_is_refused(self):
        for image in ("postgres:$TAG", "$IMAGE:1", "postgres:1$$"):
            write_template(self.templates, "alpha", services={"db": {"image": image}}, database=GONE, seed=False)
            with self.assertRaises(TemplateInvalid, msg=image):
                load_template(self.templates, "alpha")


    def test_the_seed_command_is_never_in_the_compose_file(self):
        service = dict(TEMPLATE["services"]["db"], seed={"mount": "/seed", "command": ["sh", "-c", "touch /pwned $X"]})
        text, _ = self.written(services={"db": service})
        self.assertNotIn("pwned", text)


class SeedAndStartTests(SupervisorCase):
    def test_the_seed_runs_in_its_service_as_an_argument_list(self):
        command = ["psql", "-U", "app", "-c", "select '$x; rm -rf /'"]
        write_template(self.templates, "alpha", services={"db": dict(
            TEMPLATE["services"]["db"], seed={"mount": "/seed", "command": command})})
        self.supervisor.request("alpha", "T-1", "a")
        self.assertEqual(self.runtime.seeds, [{"name": "alpha-1", "service": "db", "command": command}])
        self.assertEqual(self.runtime.projects["alpha-1"]["seed_from"], os.path.join(self.templates, "alpha", "seed"))

    def test_a_template_without_a_seed_runs_none(self):
        write_template(self.templates, "alpha", services={"cache": {"image": "redis:7"}}, database=GONE, seed=False)
        self.supervisor.request("alpha", "T-1", "a")
        self.assertEqual(self.runtime.seeds, [])
        self.assertEqual(self.runtime.events, [("start", "alpha-1"), ("route", "alpha-1")])
        self.assertIsNone(self.runtime.projects["alpha-1"]["seed_from"])

    def test_the_first_compose_file_is_the_one_the_supervisor_wrote(self):
        slot = self.supervisor.request("alpha", "T-1", "a")
        first, second = slot["deploy"]["compose_files"]
        self.assertEqual(first, os.path.join(self.settings.work_dir, "alpha-1", "compose.yaml"))
        self.assertEqual(second, os.path.join(self.settings.work_dir, "alpha-1", "compose.labels.json"))
        self.assertEqual(slot["deploy"]["env"]["COMPOSE_FILE"], ":".join([first, second]))
        self.assertNotIn("SLOT_TEMPLATE_DIR", slot["deploy"]["env"])  # dropped: nothing uses it
        self.assertNotIn("QA_VIEW", slot["deploy"]["env"])  # the project's env is in its own file
        self.assertEqual(self.runtime.projects["alpha-1"]["project_env"], {"QA_VIEW": "off"})
        self.assertEqual(slot["deploy"]["project_env_file"], os.path.join(self.settings.work_dir, "alpha-1", "project.env"))
        self.assertEqual(slot["deploy"]["env_file"], os.path.join(self.settings.work_dir, "alpha-1", ".env"))
        self.assertEqual(self.runtime.projects["alpha-1"]["compose"]["services"]["app"]["ports"][0]["published"],
                         "20000")

    def test_slots_is_enforced_and_a_huge_one_is_cheap(self):
        write_template(self.templates, "alpha", slots=1000)
        self.supervisor.request("alpha", "T-1", "a")
        self.assertEqual(self.supervisor.request("alpha", "T-2", "a")["slot"], "alpha-2")
        write_template(self.templates, "alpha", slots=1)
        with self.assertRaises(ProjectCapReached):
            self.supervisor.request("alpha", "T-3", "a")

    def test_reset_of_a_slot_the_template_no_longer_has_says_so(self):
        self.supervisor.request("alpha", "T-1", "a")
        second = self.supervisor.request("alpha", "T-2", "a")["slot"]
        write_template(self.templates, "alpha", slots=1)
        with self.assertRaises(ConfigError) as caught:
            self.supervisor.reset(second)
        self.assertIn("now has 1 slots", str(caught.exception))
        self.assertIn(second, self.runtime.projects)  # untouched

    def test_a_broken_template_leaves_a_running_slot_alone(self):
        self.supervisor.request("alpha", "T-1", "a")
        write_template(self.templates, "alpha", slots=0)
        with self.assertRaises(TemplateInvalid):
            self.supervisor.reset("alpha-1")
        self.assertIn("alpha-1", self.runtime.projects)
        self.assertEqual(self.runtime.events.count(("stop", "alpha-1")), 0)


class PlaceholdersAndExactValuesTests(SupervisorCase):
    AWKWARD = "it's \"q\" $x # y \\ `z` {{b}} \U0001F600 caf\u00e9"

    def test_slot_placeholders_in_env_and_environment(self):
        write_template(self.templates, "alpha",
                       env={"PUBLIC_URL": "{slot_url}", "WHO": "{slot} on {slot_host}", "LIT": "{{slot}}"},
                       services={"db": {"image": "x:1", "environment": {"URL": "{slot_url}api", "NAME": "{slot}",
                                                                         "H": "{slot_host}", "L": "{{x}}"}}},
                       database=GONE, seed=False)
        slot = self.supervisor.request("alpha", "T-1", "a")
        env = self.runtime.projects["alpha-1"]["project_env"]
        self.assertEqual((env["PUBLIC_URL"], env["WHO"], env["LIT"]),
                         ("https://alpha-1.slots.test/", "alpha-1 on alpha-1.slots.test", "{slot}"))
        db = self.runtime.projects["alpha-1"]["compose"]["services"]["db"]["environment"]
        self.assertEqual(db, {"URL": "https://alpha-1.slots.test/api", "NAME": "alpha-1",
                              "H": "alpha-1.slots.test", "L": "{x}"})

    def test_awkward_values_reach_the_compose_file_exactly(self):
        value = self.AWKWARD
        write_template(self.templates, "alpha", env={"X": value},
                       services={"db": {"image": "x:1", "environment": {"E": value}}}, database=GONE, seed=False)
        self.supervisor.request("alpha", "T-1", "a")
        compose = self.runtime.projects["alpha-1"]["compose"]
        text = render_compose(compose)
        wrote = yaml.safe_load(text)["services"]["db"]["environment"]["E"]
        # compose reads "$$" as "$"; read it that way and the value is the one the template wrote.
        self.assertEqual(wrote.replace("$$", "$"), value.replace("{{b}}", "{b}"))
        self.assertIn("\U0001F600", text)  # written as the character, not as a surrogate pair
        self.assertNotIn("\\ud83d", text)
        self.assertEqual(self.runtime.projects["alpha-1"]["project_env"]["X"], value.replace("{{b}}", "{b}"))


class SeveralSeedsTests(SupervisorCase):
    def three(self):
        def seeded(word, mount="/seed"):
            return {"image": "x:1", "seed": {"mount": mount, "command": ["echo", word]}}
        return {"zeta": seeded("one"), "mid": {"image": "x:1"}, "alpha": seeded("two", "/data"),
                "beta": seeded("three")}

    def test_every_seeded_service_runs_its_own_command_in_the_order_written(self):
        write_template(self.templates, "alpha", services=self.three(), database=GONE)
        self.supervisor.request("alpha", "T-1", "a")
        self.assertEqual(self.runtime.seeds, [
            {"name": "alpha-1", "service": "zeta", "command": ["echo", "one"]},
            {"name": "alpha-1", "service": "alpha", "command": ["echo", "two"]},
            {"name": "alpha-1", "service": "beta", "command": ["echo", "three"]}])
        self.assertEqual(self.runtime.events, [("start", "alpha-1"), ("seed", "alpha-1"), ("seed", "alpha-1"),
                                               ("seed", "alpha-1"), ("route", "alpha-1")])

    def test_a_reset_seeds_them_all_again_in_the_same_order(self):
        write_template(self.templates, "alpha", services=self.three(), database=GONE)
        self.supervisor.request("alpha", "T-1", "a")
        self.runtime.seeds.clear()
        self.supervisor.reset("alpha-1")
        self.assertEqual([s["service"] for s in self.runtime.seeds], ["zeta", "alpha", "beta"])
