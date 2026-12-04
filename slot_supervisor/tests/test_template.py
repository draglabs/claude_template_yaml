"""slot.yaml: what is read, and every rule that refuses it."""
import copy
import os

from helpers import GONE, TEMPLATE, SupervisorCase, write_raw, write_template
from slots.errors import NotFound, TemplateInvalid
from slots.templates import MAX_FILE_BYTES, format_database, load_template, parse_template

HERE = os.path.dirname(os.path.abspath(__file__))
DEMO = os.path.join(os.path.dirname(HERE), "examples")


def mutated(path, value):
    """TEMPLATE with the item at `path` (a list of keys) set to `value`; a missing last key is added."""
    data = copy.deepcopy(TEMPLATE)
    node = data
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return data


class TemplateCase(SupervisorCase):
    def problems(self, **changes):
        write_template(self.templates, "t", **changes)
        with self.assertRaises(TemplateInvalid) as caught:
            load_template(self.templates, "t")
        return caught.exception.problems

    def refused(self, data, *needles):
        """The template is refused, and some sentence has each needle in it."""
        problems = self.problems(**data)
        for needle in needles:
            self.assertTrue(any(needle in p for p in problems), "%r not in %r" % (needle, problems))
        return problems

    def refused_text(self, text, *needles, seed=True):
        write_raw(self.templates, "t", text, seed)
        with self.assertRaises(TemplateInvalid) as caught:
            load_template(self.templates, "t")
        for needle in needles:
            self.assertTrue(any(needle in p for p in caught.exception.problems), caught.exception.problems)

    def service(self, **changes):
        data = copy.deepcopy(TEMPLATE["services"])
        data["db"].update(changes)
        return {"services": data}


class ReadingTests(TemplateCase):
    def test_a_good_template_is_read(self):
        write_template(self.templates, "t")
        template = load_template(self.templates, "t")
        self.assertEqual((template.slots, template.internal_port, template.health_path), (2, 3000, "/healthz"))
        self.assertEqual(template.env, {"QA_VIEW": "off"})
        self.assertEqual(template.ports, ["app", "db"])
        db = template.services[0]
        self.assertEqual((db.name, db.image, db.port, db.data), ("db", "postgres:18-alpine", 5432,
                                                                  ("/var/lib/postgresql/data",)))
        self.assertEqual([x.name for x in template.seeded], ["db"])

    def test_the_demo_example_loads(self):
        template = load_template(DEMO, "demo")
        self.assertEqual(template.ports, ["app", "db"])
        self.assertEqual(template.seeded[0].seed.mount, "/seed")
        self.assertEqual(sorted(os.listdir(os.path.join(DEMO, "demo"))), ["seed", "slot.yaml"])

    def test_no_template_is_not_found(self):
        with self.assertRaises(NotFound):
            load_template(self.templates, "nothing")

    def test_a_template_without_services_or_optional_keys(self):
        write_raw(self.templates, "t", "version: 1\nslots: 1\napp: {internal_port: 80, health_path: /}\n", seed=False)
        template = load_template(self.templates, "t")
        self.assertEqual((template.ports, template.env, template.database), (["app"], {}, None))

    def test_every_refusal_is_reported_together(self):
        problems = self.problems(version=2, slots=0, services={"app": {"image": "x"}})
        self.assertGreaterEqual(len(problems), 3)

    def test_no_slot_json_anywhere_in_the_supervisor(self):
        needle = "slot" + ".json"
        root = os.path.dirname(HERE)
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in files + dirs:
                self.assertNotIn(needle, name)
            for name in files:
                with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as handle:
                    self.assertFalse(needle in handle.read(), "%s mentions %s" % (os.path.join(folder, name), needle))


class YamlSafetyTests(TemplateCase):
    GOOD = "version: 1\nslots: 1\napp: {internal_port: 80, health_path: /}\n"

    def test_an_anchor_and_an_alias_are_refused(self):
        self.refused_text(self.GOOD + "env: &e {A: b}\nservices: {}\nx: *e\n", "anchor or alias")
        bomb = "a: &a [x, x]\nb: &b [*a, *a]\nc: &c [*b, *b]\n"
        self.refused_text(bomb, "anchor or alias")

    def test_an_anchor_alone_is_refused(self):
        self.refused_text(self.GOOD + "env: &e {A: b}\n", "anchor or alias")

    def test_a_tag_is_refused(self):
        self.refused_text("version: !!int 1\nslots: 1\napp: {internal_port: 80, health_path: /}\n", "tag")
        self.refused_text("!!python/object/apply:os.system [id]\n", "tag")

    def test_a_file_over_the_limit_is_refused_before_parsing(self):
        text = self.GOOD + "# " + "x" * MAX_FILE_BYTES + "\n"
        self.refused_text(text, "over %d bytes" % MAX_FILE_BYTES)
        # Even a file that is not YAML at all: the size is the first thing looked at.
        self.refused_text("[" * (MAX_FILE_BYTES + 10), "over %d bytes" % MAX_FILE_BYTES)

    def test_deep_nesting_is_a_refusal_not_a_crash(self):
        self.refused_text("[" * 20000, "nests deeper")

    def test_the_top_level_must_be_a_mapping(self):
        self.refused_text("- a\n- b\n", "slot.yaml must be a mapping")
        self.refused_text("", "slot.yaml is empty; it needs version, slots and app")
        self.refused_text("# only a comment\n", "slot.yaml is empty")

    def test_duplicate_keys_are_refused(self):
        self.refused_text(self.GOOD + "slots: 2\n", "the key 'slots' twice")

    def test_keys_that_are_not_strings_are_refused(self):
        self.refused_text(self.GOOD + "1: a\n", "not a plain string")
        self.refused_text(self.GOOD + "yes: a\n", "not a plain string")
        self.refused_text(self.GOOD + "null: a\n", "not a plain string")

    def test_the_merge_key_is_refused(self):
        self.refused_text(self.GOOD + "services:\n  db:\n    <<: {image: postgres:18}\n", "not a plain string")

    def test_odd_number_forms_are_refused(self):
        for form in ("0x1", "010", "1_0", "0b1", "1:30"):
            self.refused_text("version: 1\nslots: %s\napp: {internal_port: 80, health_path: /}\n" % form,
                              "plain decimal digits")

    def test_two_documents_and_bad_syntax_are_refused(self):
        self.refused_text(self.GOOD + "---\nversion: 1\n", "not valid YAML")
        self.refused_text("a: [\n", "not valid YAML")
        self.refused_text("a:\n\t- b\n", "line 2 is indented with a tab; indent with spaces")

    def test_a_file_that_is_not_utf8_is_refused(self):
        directory = write_raw(self.templates, "t", "x")
        with open(os.path.join(directory, "slot.yaml"), "wb") as handle:
            handle.write(b"version: 1\n\xff\xfe\n")
        with self.assertRaises(TemplateInvalid):
            load_template(self.templates, "t")

    def test_a_link_is_not_a_template(self):
        directory = write_raw(self.templates, "t", self.GOOD)
        os.remove(os.path.join(directory, "slot.yaml"))
        os.symlink("/etc/hosts", os.path.join(directory, "slot.yaml"))
        with self.assertRaises(TemplateInvalid) as caught:
            load_template(self.templates, "t")
        self.assertNotIn("127.0.0.1", str(caught.exception))  # nothing of the other file is echoed


class RuleTests(TemplateCase):
    """One refusal sentence per rule, each naming its key."""

    def test_unknown_keys_at_every_level(self):
        self.refused(dict(TEMPLATE, surprise=1), "slot.yaml has an unknown key 'surprise'")
        self.refused(mutated(["app", "base_path"], "/x"), "app has an unknown key 'base_path'")
        self.refused(self.service(privileged=True), "services.db has an unknown key 'privileged'")
        self.refused(self.service(healthcheck={"test": ["NONE"], "network": "host"}),
                     "services.db.healthcheck has an unknown key 'network'")
        self.refused(self.service(seed={"mount": "/seed", "command": ["true"], "user": "root"}),
                     "services.db.seed has an unknown key 'user'")

    def test_version(self):
        for value in (2, 0, "1", 1.0, True, None):
            self.refused(dict(TEMPLATE, version=value), "version must be 1")

    def test_missing_required_keys(self):
        for key in ("version", "slots", "app"):
            self.refused({key: GONE}, "missing the key %s" % key)
        self.refused(mutated(["app"], {"internal_port": 80}), "app is missing the key health_path")
        self.refused(mutated(["app"], {"health_path": "/"}), "app is missing the key internal_port")
        self.refused({"services": {"db": {}}}, "services.db is missing the key image")

    def test_slots(self):
        for value in (0, -1, 1.5, "2", True, None, 10 ** 6):
            self.refused(dict(TEMPLATE, slots=value), "slots must be a whole number above zero")

    def test_app_values(self):
        for value in (0, 65536, "80", 80.0, True, None):
            self.refused(mutated(["app", "internal_port"], value), "app.internal_port must be")
        for value in ("healthz", "", 5, "/a b", "/a\nb", "/a?x=1", "/" + "a" * 300):
            self.refused(mutated(["app", "health_path"], value), "app.health_path must start with '/'")

    def test_a_service_named_app(self):
        self.refused({"services": {"app": {"image": "nginx:1"}}}, "a service named app is refused")

    def test_service_names(self):
        for name in ("Db", "1db", "my-db", "db.x", "", "d" * 33, "db name"):
            self.refused({"services": {name: {"image": "nginx:1"}}}, "service name")
        # A service name becomes SLOT_PORT_<NAME>: no hyphen, so the env name stays valid.
        write_template(self.templates, "t", services={"my_db2": {"image": "nginx:1", "port": 80}}, database=GONE)
        self.assertEqual(load_template(self.templates, "t").ports, ["app", "my_db2"])

    def test_image_references(self):
        good = ["postgres:18-alpine", "nginx:1", "library/redis:7.2", "ghcr.io/org/app:v1_2-rc.1",
                "registry.example.test:5000/team/app:1", "localhost:5000/x:1", "a" * 1 + ":t",
                "redis@sha256:" + "a" * 64, "redis:7@sha256:" + "0" * 64, "org/some__name.v1-x:tag"]
        bad = ["", "postgres", "nginx:", ":1", "-nginx:1", "nginx:1 ", " nginx:1", "nginx :1", "nginx:1\n",
               "nginx:$TAG", "$IMAGE:1", "nginx:1;id", "nginx:1&&id", "NGINX:1", "org//app:1", "/app:1",
               "org/:1", "app:-1", "app:.1", "redis@sha256:abc", "redis@md5:" + "a" * 32,
               "redis:1@sha256:" + "A" * 64, "a" * 250 + ":tag12345", "img:1\x00", "img:1`id`", "img:1'x'",
               "http://evil.test/img:1", "evil.test/../img:1", 5, None, ["nginx:1"], True]
        for image in good:
            write_template(self.templates, "t", services={"x": {"image": image}}, database=GONE)
            load_template(self.templates, "t")
        for image in bad:
            self.refused({"services": {"x": {"image": image}}, "database": GONE}, "x.image must be a plain image reference")

    def test_environment_and_env_are_maps_of_string_to_string(self):
        for value in (1, 1.5, None, True, ["a"], {"a": "b"}):
            self.refused(self.service(environment={"MODE": value}), "services.db.environment.MODE must be a string")
            self.refused(dict(TEMPLATE, env={"MODE": value}), "env.MODE must be a string")
        # Written the way a person writes it: YAML turns each of these into a non-string.
        for plain in ("off", "yes", "No", "1", "1.5", "null", "~", "2026-01-02", "true", "0o7"):
            text = "version: 1\nslots: 1\napp: {internal_port: 80, health_path: /}\nenv:\n  QA_VIEW: %s\n" % plain
            if plain == "0o7":
                continue  # a string in YAML 1.1, which is what PyYAML reads
            self.refused_text(text, 'env.QA_VIEW must be a string', '(quote it, for example "off")')
        self.refused_text("version: 1\nslots: 1\napp: {internal_port: 80, health_path: /}\nenv:\n  QA_VIEW: \"off\"\n"
                          "services:\n  x:\n    image: x:1\n    environment:\n      A: no\n",
                          "services.x.environment.A must be a string")
        for bad in ("a", ["a"], "x", 1):
            self.refused(self.service(environment=bad), "services.db.environment must be a map of string to string")
            self.refused(dict(TEMPLATE, env=bad), "env must be a map of string to string")
        self.refused(self.service(environment={"1X": "a"}), "services.db.environment.1X name")
        self.refused(self.service(environment={"A-B": "a"}), "services.db.environment.A-B name")
        self.refused(self.service(environment={"A": "a\nB=c"}), "services.db.environment.A value")
        self.refused(self.service(environment={"A": "x" * 5000}), "services.db.environment.A value")

    def test_env_names(self):
        for name in ("SLOT_X", "SLOT_PORT_APP", "COMPOSE_FILE", "COMPOSE_PROJECT_NAME", "DOCKER_HOST"):
            self.refused(dict(TEMPLATE, env={name: "x"}),
                         "env.%s name must not begin with SLOT_, COMPOSE_ or DOCKER_" % name)
        self.refused(dict(TEMPLATE, env={"slot_x": "x"}), "env.slot_x name")
        for name in ("lower", "A-B", "1A", "", "A" * 65):
            self.refused(dict(TEMPLATE, env={name: "x"}), " name must be")
        # Anything else is only a value in the slot's env file: the runtime keeps it out of commands.
        write_template(self.templates, "t", env={"PATH": "/x", "HOME": "/h", "HTTP_PROXY": "p", "LD_PRELOAD": "l",
                                                 "NODE_OPTIONS": "n", "ENV": "e"})
        self.assertEqual(len(load_template(self.templates, "t").env), 6)

    def test_env_values_are_carried_exactly_so_only_what_cannot_be_is_refused(self):
        awkward = ["a #b", "$HOME", "${{X}}", 'a"b', "a'b", "a\\b", "a`b", " a", "a ", "caf\u00e9", "\U0001F600",
                   "it's \"quoted\" $x # y \\ `z`", "", "{{literal}}", "{slot}-{slot_host}-{slot_url}",
                   "ends\\", "it's \"", "a\tb", "\t", "tab\t"]
        for value in awkward:
            write_template(self.templates, "t", env={"X": value}, services={"s": {"image": "x:1",
                                                                                   "environment": {"E": value}}},
                           database=GONE, seed=False)
            template = load_template(self.templates, "t")
            self.assertEqual(template.env["X"], value)
        for value in ("a\nCOMPOSE_FILE=/x", "a\rb", "a\x00b", "a\x7fb", "a\x0bb", "a\x85b", "a\u2028b", "a\u2029b", "\x1b[0m"):
            self.refused(dict(TEMPLATE, env={"X": value}), "env.X value must be one line")
            self.refused(self.service(environment={"E": value}), "services.db.environment.E value must be one line")

    def test_value_placeholders_and_braces(self):
        for value in ("{port_db}", "{host}", "{unknown}", "{", "}", "a{b", "{slot", "x}", "{{x}", "{x}}", "{}", "{slot.__class__}"):
            self.refused(dict(TEMPLATE, env={"X": value}), "env.X has ")
            self.refused(self.service(environment={"E": value}), "services.db.environment.E has ")
        self.refused(dict(TEMPLATE, env={"X": "{nope}"}),
                     "{slot}, {slot_host} and {slot_url}; write {{ and }} for literal braces")
        from slots.templates import expand_braces
        values = {"slot": "a-1", "slot_host": "a-1.h.test", "slot_url": "https://a-1.h.test/"}
        self.assertEqual(expand_braces("{slot}|{slot_host}|{slot_url}|{{slot}}|}}{{", values),
                         "a-1|a-1.h.test|https://a-1.h.test/|{slot}|}{")
        self.assertEqual(expand_braces("{{{slot}}}", values), "{a-1}")

    def test_port(self):
        for value in (0, 65536, -1, "5432", 5432.0, True, None):
            self.refused(self.service(port=value), "services.db.port must be a whole number from 1 to 65535")

    def test_healthcheck(self):
        for test in ("pg_isready", [], ["pg_isready"], ["CMD"], ["CMD-SHELL"], ["CMD-SHELL", "a", "b"], ["NONE", "x"],
                     ["CMD", 1], ["--net=host", "x"], None, ["CMD", "a\x00b"], ["CMD", "x" * 5000]):
            self.refused(self.service(healthcheck={"test": test}), "services.db.healthcheck.test must be")
        self.refused(self.service(healthcheck={"interval": "2s"}), "services.db.healthcheck is missing the key test")
        for key in ("interval", "timeout", "start_period"):
            for value in (2, "2", "s", "2 s", "-1s", "1d", "2s;", "01s", "1" * 8 + "s", None, "1.5s"):
                self.refused(self.service(healthcheck={"test": ["NONE"], key: value}),
                             "services.db.healthcheck.%s must be a duration" % key)
        for value in (0, -1, 1001, "3", 1.5, True, None):
            self.refused(self.service(healthcheck={"test": ["NONE"], "retries": value}),
                         "services.db.healthcheck.retries must be a whole number from 1 to 1000")
        write_template(self.templates, "t", **self.service(healthcheck={
            "test": ["CMD", "true"], "interval": "500ms", "timeout": "1m", "retries": 3, "start_period": "0s"}))
        load_template(self.templates, "t")

    def test_container_paths(self):
        bad = ["relative/path", "", "/", "//", "/a//b", "/a/", "/a/./b", "/a/../b", "/..", "/a:b", "/a b", "/a$b",
               "/a;b", "/proc", "/sys/x", "/dev/shm", "/a\nb", "/" + "a" * 300, 5, None, "~/x", "/a*", "C:/x"]
        for path in bad:
            self.refused(self.service(data=[path]), "services.db.data has")
            self.refused(self.service(seed={"mount": path, "command": ["true"]}), "services.db.seed.mount must be")
        self.refused(self.service(data="/var/lib/x"), "services.db.data must be a list")
        self.refused(self.service(data=["/a", "/a"]), "same as or inside (or holds) another path")
        self.refused(self.service(data=["/a", "/a/b"]), "same as or inside (or holds) another path")
        self.refused(self.service(data=["/a/b"], seed={"mount": "/a", "command": ["true"]}), "overlaps a data or tmpfs path")
        self.refused(self.service(data=["/seed/x"], seed={"mount": "/seed", "command": ["true"]}), "overlaps a data or tmpfs path")
        self.refused(self.service(data=["/data"], seed={"mount": "/data", "command": ["true"]}), "overlaps a data or tmpfs path")

    def test_seed_command(self):
        for command in ("psql -f x", [], [""], ["psql", ""], ["-rf", "x"], [1], None, ["a\x00"], ["x"] * 65):
            self.refused(self.service(seed={"mount": "/seed", "command": command}), "services.db.seed.command must be")
        self.refused(self.service(seed={"mount": "/seed"}), "services.db.seed is missing the key command")
        self.refused(self.service(seed={"command": ["true"]}), "services.db.seed is missing the key mount")
        # A later argument may begin with "-": only the program is checked, the runtime adds "--".
        write_template(self.templates, "t", **self.service(seed={"mount": "/seed", "command": ["psql", "-f", "/seed/x"]}))
        load_template(self.templates, "t")

    def test_seed_on_several_services_keeps_the_order_written(self):
        def seed(word):
            return {"mount": "/seed", "command": ["echo", word]}
        services = {"zeta": {"image": "x:1", "seed": seed("1")}, "alpha": {"image": "y:1", "seed": seed("2")},
                    "mid": {"image": "z:1"}, "beta": {"image": "y:1", "seed": seed("3")}}
        write_template(self.templates, "t", services=services, database=GONE)
        template = load_template(self.templates, "t")
        self.assertEqual([s.name for s in template.seeded], ["zeta", "alpha", "beta"])
        self.assertEqual([s.name for s in template.services], ["zeta", "alpha", "mid", "beta"])

    def test_seed_needs_a_seed_directory(self):
        write_template(self.templates, "t", seed=False)
        with self.assertRaises(TemplateInvalid) as caught:
            load_template(self.templates, "t")
        self.assertIn("seed names the template's seed/ directory", str(caught.exception))

    def test_a_seed_directory_with_a_link_is_refused(self):
        directory = write_template(self.templates, "t")
        os.symlink("/etc", os.path.join(directory, "seed", "etc"))
        with self.assertRaises(TemplateInvalid):
            load_template(self.templates, "t")
        os.remove(os.path.join(directory, "seed", "etc"))
        load_template(self.templates, "t")
        # seed/ itself a link to a host directory
        os.rename(os.path.join(directory, "seed"), os.path.join(directory, "real"))
        os.symlink(os.path.join(directory, "real"), os.path.join(directory, "seed"))
        with self.assertRaises(TemplateInvalid):
            load_template(self.templates, "t")

    def test_database_placeholders(self):
        for pattern in ("postgres://{hostname}/x", "x://{port_cache}", "{port_}", "{}", "x://{host", "x://host}",
                        "{host.__class__}", "{0}", "x://{port_db!r}", "{{host}}", "a b", "", 5, ["x"]):
            self.refused(dict(TEMPLATE, database=pattern), "database ")
        ok = "pg://u:p%24@{host}:{port_db}/{slot}?app={port_app}"
        write_template(self.templates, "t", database=ok)
        self.assertEqual(load_template(self.templates, "t").database, ok)

    def test_format_database_is_strict_substitution(self):
        self.assertEqual(format_database("{host}:{port_db}/{slot}", "h", "p-1", {"db": 7, "app": 6}), "h:7/p-1")
        # Not str.format: attribute access, indexes and conversions are not read.
        for hostile in ("{host.__class__}", "{0}", "{host!r}", "{host:>99}", "{port_db.real}"):
            with self.assertRaises(KeyError, msg=hostile):
                format_database(hostile, "h", "p-1", {"db": 7})
        self.assertEqual(format_database("{{host}}", "h", "p-1", {}), "{h}")  # the braces are not special

    def test_limits(self):
        many = {"s%d" % n: {"image": "x:1"} for n in range(17)}
        self.refused({"services": many, "database": GONE}, "services has more than 16")
        self.refused(self.service(data=["/d%d" % n for n in range(17)]), "services.db.data must be a list of at most 16")


class ParseTests(TemplateCase):
    def test_parse_template_takes_bytes_and_a_seed_flag(self):
        import yaml
        data = yaml.safe_dump(TEMPLATE).encode()
        self.assertEqual(parse_template(data, "p", "/d", self.tmp, "src").project, "p")
        with self.assertRaises(TemplateInvalid) as caught:
            parse_template(data, "p", "/d", False, "src")
        self.assertTrue(str(caught.exception).startswith("src: "))
        self.assertIsInstance(caught.exception.problems, list)
