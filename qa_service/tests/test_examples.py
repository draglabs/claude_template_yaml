"""The install files: the examples load through the real loader and hold placeholders only, and the
Dockerfile, run script and front-door block are as described (one test reads the README's `docker run` block).

These are text assertions on the files, which is right here: the files are the artefacts. No network.
"""
import dataclasses
import json
import os
import re
import shutil
import tempfile
import unittest

import helpers  # noqa: F401  (puts the package on the path)
from qa.registry import Registry

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES = os.path.join(HERE, "examples")


def read(*parts):
    with open(os.path.join(HERE, *parts), encoding="utf-8") as handle:
        return handle.read()


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


class ExampleFilesTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.projects, self.secrets, self.data = (os.path.join(self.root, name) for name in ("projects", "secrets", "data"))
        for path in (self.projects, self.secrets, self.data):
            os.mkdir(path)
        os.chmod(self.secrets, 0o700)
        os.chmod(self.data, 0o700)

    def install(self, name="example"):
        shutil.copy(os.path.join(EXAMPLES, "project.example.json"), os.path.join(self.projects, name + ".json"))
        shutil.copy(os.path.join(EXAMPLES, "secrets.example.json"), os.path.join(self.secrets, name + ".json"))
        os.chmod(os.path.join(self.secrets, name + ".json"), 0o600)

    def test_the_examples_load_through_the_real_loader(self):
        self.install()
        registry = Registry.load(self.projects, self.secrets, self.data)
        project = registry.current("example")
        self.assertEqual(project.registration.qa_host, "qa.example.test")
        self.assertEqual(project.secrets.users, {})
        self.assertIsNone(registry.by_host("release.example.test"))
        self.assertNotIn("release_host", json.dumps(dataclasses.asdict(project.registration)))

    def test_the_example_registration_has_every_required_and_optional_key(self):
        from qa.registry import REGISTRATION_OPTIONAL, REGISTRATION_REQUIRED
        with open(os.path.join(EXAMPLES, "project.example.json"), encoding="utf-8") as handle:
            keys = set(json.load(handle))
        self.assertEqual(keys, set(REGISTRATION_REQUIRED) | set(REGISTRATION_OPTIONAL))

    # The fixed words the format needs: a project's name, a ticket prefix, the Planning project's name, a repo's name and its
    # board project, and a link's label. None is a credential or an address.
    FIXED_WORDS = {"example", "EXA", "Planning", "website", "Website", "Test harness", "v{version}", "tag",
                   "harness_not_passed", "no_harness_result", "dev_behind_main"}

    def test_every_value_is_plainly_a_placeholder(self):
        def values(item):
            if isinstance(item, str):
                yield item
            elif isinstance(item, dict):
                for value in item.values():
                    yield from values(value)
            elif isinstance(item, list):
                for value in item:
                    yield from values(value)

        for name in ("project.example.json", "secrets.example.json"):
            with open(os.path.join(EXAMPLES, name), encoding="utf-8") as handle:
                for value in values(json.load(handle)):
                    plain = (value.startswith("REPLACE-") or value in self.FIXED_WORDS
                             or re.fullmatch(r"(https://)?([a-z0-9-]+\.)*example\.test(/[A-Za-z0-9/_.-]*)?", value)
                             or value in ("example-group/website",))
                    self.assertTrue(plain, "%s: %r is not plainly a placeholder" % (name, value))
        with open(os.path.join(EXAMPLES, "secrets.example.json"), encoding="utf-8") as handle:
            secrets = json.load(handle)
        self.assertEqual(secrets["users"], {}, "no password hash is shipped: users are added with the command")
        self.assertGreaterEqual(len(secrets["webhook_secrets"]["harness"]), 16)

    def test_no_example_file_holds_a_real_name(self):
        for name in os.listdir(EXAMPLES):
            text = read("examples", name)
            for word in ("@",):
                self.assertNotIn(word, text, name)
            for host in re.findall(r"https?://([A-Za-z0-9.-]+)", text):
                self.assertTrue(host.endswith("example.test"), (name, host))


class DockerfileTest(unittest.TestCase):
    def setUp(self):
        self.text = read("Dockerfile")
        self.lines = [line.strip() for line in self.text.splitlines() if not line.strip().startswith("#")]

    def test_runs_as_a_numeric_non_root_user(self):
        users = [line for line in self.lines if line.startswith("USER ")]
        self.assertEqual(len(users), 1)
        uid = users[0].split()[1].split(":")[0]
        self.assertTrue(uid.isdigit() and int(uid) != 0, users[0])

    def test_base_image_is_pinned_by_tag(self):
        froms = [line for line in self.lines if line.startswith("FROM ")]
        self.assertEqual(len(froms), 1)
        image = froms[0].split()[1]
        self.assertRegex(image, r"^[a-z0-9./-]+:[0-9][A-Za-z0-9._-]*$")
        self.assertNotIn(":latest", image)

    def test_copies_only_what_the_service_needs(self):
        copies = [line for line in self.lines if line.startswith(("COPY ", "ADD "))]
        self.assertEqual(sorted(copies), sorted(["COPY requirements.txt ./", "COPY qa/ ./qa/",
                                                  "COPY bin/qa-service bin/qa-healthcheck ./bin/"]))
        ignored = read(".dockerignore")
        for name in ("tests/", "examples/", "README.md", "qa/fakes/"):
            self.assertIn(name, ignored)

    def test_nothing_the_image_runs_imports_the_fakes(self):
        """`qa/fakes/` is test support and is left out of the image: no module of the service, no script, imports it."""
        import ast
        sources = []
        for folder, _, files in os.walk(os.path.join(HERE, "qa")):
            if os.path.relpath(folder, HERE).startswith(os.path.join("qa", "fakes")):
                continue
            sources += [os.path.join(folder, name) for name in files if name.endswith(".py")]
        sources += [os.path.join(HERE, "bin", name) for name in os.listdir(os.path.join(HERE, "bin"))]
        self.assertGreater(len(sources), 40)
        for path in sources:
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read())
            for node in ast.walk(tree):
                names = [node.module or ""] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names] if isinstance(node, ast.Import) else []
                for name in names:
                    self.assertNotIn("fakes", name.split("."), "%s imports %s" % (path, name))
                if isinstance(node, ast.ImportFrom):
                    self.assertFalse(any(a.name == "fakes" for a in node.names), path)

    def test_installs_exactly_the_pinned_requirements(self):
        installs = [line for line in self.lines if "pip install" in line]
        self.assertEqual(len(installs), 1)
        self.assertIn("--no-cache-dir", installs[0])
        self.assertIn("-r requirements.txt", installs[0])
        pins = [line for line in read("requirements.txt").splitlines() if line.strip()]
        # Jinja2 with MarkupSafe, waitress, and the Anthropic SDK (W-H5) with every package it brings, each pinned exactly.
        self.assertEqual(len(pins), 19)
        self.assertTrue(all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*==[0-9.]+", pin) for pin in pins), pins)
        names = {pin.split("==")[0].lower().replace("_", "-") for pin in pins}
        self.assertTrue({"jinja2", "markupsafe", "waitress", "anthropic", "httpx2", "pydantic"} <= names, names)

    def test_the_settings_are_in_the_image_and_no_secret_is(self):
        for line in ("QA_LISTEN=0.0.0.0:8080", "QA_PROJECTS_DIR=/etc/qa-service/projects",
                     "QA_SECRETS_DIR=/etc/qa-service/secrets", "QA_DATA_DIR=/var/lib/qa-service",
                     "QA_FRAMEWORK_COMMIT=${QA_FRAMEWORK_COMMIT}", "PYTHONUNBUFFERED=1"):
            self.assertIn(line, self.text)
        self.assertIn("ARG QA_FRAMEWORK_COMMIT", self.text)
        self.assertNotRegex(self.text, r"(?i)token|password|secret_key|board_key")

    def test_healthcheck_and_exec_form_entry_point(self):
        self.assertIn("EXPOSE 8080", self.lines)
        self.assertTrue(any(line.startswith("HEALTHCHECK ") and line.endswith('["qa-healthcheck"]') for line in self.lines))
        self.assertIn('ENTRYPOINT ["qa-service", "serve"]', self.lines)


class RunScriptTest(unittest.TestCase):
    def setUp(self):
        self.text = read("examples", "docker-run.sh")
        self.code = "\n".join(line for line in self.text.splitlines() if not line.strip().startswith("#"))

    def test_restart_memory_network_user_and_hardening(self):
        for flag in ("--restart unless-stopped", "--memory 1g", "--network", "--name qa-service", "--user 10001:10001",
                     "--cap-drop ALL", "--security-opt no-new-privileges", "--read-only", "--tmpfs /tmp"):
            self.assertIn(flag, self.code)

    def test_the_network_takes_a_value(self):
        self.assertRegex(self.code, r'--network "\$FRONT_DOOR_NETWORK"')

    def test_the_readme_documents_the_same_command(self):
        def command(text):
            joined = text.replace("\\\n", " ")
            line = next(line for line in joined.splitlines() if line.strip().startswith(("docker run", "exec docker run")))
            tokens = line.replace("exec ", "", 1).split()
            return [token.strip('"') for token in tokens]

        with open(os.path.join(HERE, "README.md"), encoding="utf-8") as handle:
            readme = handle.read()
        block = readme[readme.index("docker run --detach"):]
        block = block[:block.index("```")]
        documented, shipped = command(block), command(self.code)
        shipped = ["qa-service:latest" if token == "$IMAGE" else token for token in shipped]
        self.assertEqual(documented, shipped)
        self.assertEqual(len([t for t in documented if t == "-v"]), 3)

    def test_no_port_is_published(self):
        for line in self.code.splitlines():
            self.assertIsNone(re.search(r"(^|\s)(-p|--publish|-P|--publish-all)(\s|=|$)", line), line)
        self.assertNotIn("--network host", self.code)

    def test_mounts_exactly_the_three_directories(self):
        mounts = re.findall(r"(?:^|\s)(?:-v|--volume)\s+(\S+)", self.code)
        self.assertEqual(sorted(mounts), sorted([
            "/etc/qa-service/projects:/etc/qa-service/projects",
            "/etc/qa-service/secrets:/etc/qa-service/secrets",
            "/var/lib/qa-service:/var/lib/qa-service"]))
        self.assertNotIn("--mount", self.code)
        self.assertNotIn("docker.sock", self.code)


class NoReleaseHostTest(unittest.TestCase):
    def test_the_release_host_key_is_in_no_file_of_the_service_but_the_one_line_that_ignores_it(self):
        root = HERE
        found = []
        for folder, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if d not in ("tests", "__pycache__", ".git", "node_modules")]
            for name in names:
                if name.endswith((".pyc", ".sqlite3")):
                    continue
                path = os.path.join(folder, name)
                with open(path, encoding="utf-8", errors="replace") as handle:
                    if "release_host" in handle.read():
                        found.append(os.path.relpath(path, root))
        self.assertEqual(found, [os.path.join("qa", "registry.py")])


class CaddyBlockTest(unittest.TestCase):
    def setUp(self):
        text = read("examples", "Caddyfile.site")
        self.code = "\n".join(line for line in text.splitlines() if not line.strip().startswith("#"))

    def test_one_block_for_one_name_proxying_to_the_service(self):
        head = self.code.split("{", 1)[0]
        self.assertEqual(sorted(name.strip() for name in head.split(",")), ["qa.example.test"])
        self.assertIn("reverse_proxy qa-service:8080", self.code)

    def test_nothing_changes_the_host_or_the_path(self):
        for word in ("header_up", "rewrite", "handle_path", "uri ", "X-Forwarded"):
            self.assertNotIn(word, self.code)


if __name__ == "__main__":
    unittest.main()
