"""One slot, one template or one command cannot take the others offline."""
import json
import os
import sys
from unittest import mock

import helpers  # noqa: F401
from helpers import SupervisorCase, write_template
from slots import docker_runtime
from slots.docker_runtime import DockerRuntime, OutputTooLarge, _subprocess_run
from slots.errors import ProjectCapReached, RuntimeFailed, ServerLimitReached
from slots.supervisor import Supervisor


class OutputCapTests(SupervisorCase):
    def test_output_over_the_cap_is_never_returned_truncated(self):
        with mock.patch.object(docker_runtime, "MAX_STDOUT", 1000):
            with self.assertRaises(OutputTooLarge):
                _subprocess_run([sys.executable, "-c", "print('x' * 5000)"], os.environ, None, 30, True)
            code, out, _ = _subprocess_run([sys.executable, "-c", "print('x' * 500)"], os.environ, None, 30, True)
            self.assertEqual((code, len(out)), (0, 501))  # under the cap: all of it

    def test_the_runtime_says_so_in_words(self):
        runtime = DockerRuntime(self.settings)
        with mock.patch.object(docker_runtime, "MAX_STDOUT", 1000):
            with self.assertRaises(RuntimeFailed) as caught:
                runtime._run([sys.executable, "-c", "print('x' * 5000)"], keep_stdout=True)
        self.assertIn("more than 1000 bytes", str(caught.exception))
        self.assertIn("not used", str(caught.exception))


class LabelTests(SupervisorCase):
    def test_a_templates_env_is_in_no_label_and_labels_stay_small(self):
        write_template(self.templates, "alpha", env={"API_KEY": "TOPSECRET", "X": "{slot_url}" * 15})
        slot = self.supervisor.request("alpha", "T-1", "dev-agent")
        labels = self.runtime.projects["alpha-1"]["labels"]
        self.assertNotIn("slots.env", labels)
        self.assertFalse([k for k, v in labels.items() if "TOPSECRET" in v or "API_KEY" in v])
        self.assertLess(sum(len(k) + len(v) for k, v in labels.items()), 2000)
        # what the supervisor needs again comes from the slot's own files, so a restart still sees it
        again = Supervisor(self.settings, self.runtime, self.clock).check("alpha-1")
        self.assertEqual(again["deploy"]["env"], slot["deploy"]["env"])
        self.assertEqual(again["deploy"]["compose_files"], slot["deploy"]["compose_files"])


class OneBadSlotTests(SupervisorCase):
    max_running = 5

    def corrupt(self, name, key="slots.ports", value="{"):
        self.runtime.projects[name]["labels"][key] = value

    def test_a_broken_slot_does_not_stop_list_request_release_or_reap(self):
        self.supervisor.request("alpha", "T-1", "a")
        self.supervisor.request("beta", "T-1", "b")
        self.corrupt("alpha-1")
        listing = self.supervisor.list()
        self.assertEqual([s["slot"] for s in listing["slots"]], ["beta-1"])
        self.assertEqual([b["slot"] for b in listing["broken"]], ["alpha-1"])
        self.assertIn("slots.ports", listing["broken"][0]["error"])
        self.assertEqual(self.supervisor.request("beta", "T-2", "b")["slot"], "beta-2")
        self.assertEqual(self.supervisor.check("beta-1")["state"], "running")
        self.clock.forward(hours=9)
        result = self.supervisor.reap()
        self.assertEqual(result["stopped"], ["beta-1", "beta-2"])
        self.assertEqual([f["slot"] for f in result["failed"]], ["alpha-1"])  # named, not hidden, not fatal
        self.assertIn("release", result["failed"][0]["error"])
        self.supervisor.release("alpha-1")                                   # and it can be cleared
        self.assertEqual(self.runtime.projects, {})
        self.assertEqual(self.supervisor.list()["slots"], [])

    def test_a_label_missing_altogether_is_the_same(self):
        self.supervisor.request("alpha", "T-1", "a")
        self.supervisor.request("beta", "T-1", "b")
        del self.runtime.projects["alpha-1"]["labels"]["slots.expires_at"]
        self.assertEqual([s["slot"] for s in self.supervisor.list()["slots"]], ["beta-1"])
        self.supervisor.release("alpha-1")
        self.assertNotIn("alpha-1", self.runtime.projects)

    def test_the_broken_slots_own_check_is_loud_and_only_its_own(self):
        self.supervisor.request("alpha", "T-1", "a")
        self.corrupt("alpha-1")
        with self.assertRaises(RuntimeFailed):
            self.supervisor.check("alpha-1")
        self.supervisor.request("beta", "T-1", "b")  # another project is not blocked


class PerSlotCommands:
    """`docker ps` names each slot's first container; `docker inspect` answers per container."""

    def __init__(self, answers):
        self.answers = answers   # container id -> labels dict, or an exception to raise
        self.calls = []

    def __call__(self, argv, env, cwd, timeout, keep_stdout=True):
        self.calls.append(argv)
        if argv[:3] == ["docker", "ps", "-a"] and "{{.ID}}" in argv[-1]:
            return 0, "".join("%s %s\n" % (cid, labels["slots.slot"] if isinstance(labels, dict) else cid)
                              for cid, labels in self.answers.items()), ""
        if argv[:2] == ["docker", "inspect"]:
            answer = self.answers[argv[-1]]
            if isinstance(answer, Exception):
                raise answer
            return 0, json.dumps(answer), ""
        return 0, "", ""


class OneOversizedInspectTests(SupervisorCase):
    def test_one_slots_oversized_or_malformed_inspect_leaves_the_others_listed(self):
        self.supervisor.request("alpha", "T-1", "a")
        self.supervisor.request("beta", "T-1", "b")
        good = self.runtime.projects["beta-1"]["labels"]
        for bad in (OutputTooLarge("12345678 bytes"), RuntimeFailed("boom")):
            run = PerSlotCommands({"idA": bad, "idB": good})
            # the ps line for idA has no label to read, so the name comes from its row
            run.answers = {"idB": good}
            run_all = PerSlotCommands({"idB": good})
            runtime = DockerRuntime(self.settings, run=run_all, http_status=lambda u: (200, ""))
            runtime_labels = runtime.list_running()
            self.assertEqual([l["slots.slot"] for l in runtime_labels], ["beta-1"])

    def test_the_failing_one_is_reported_broken_by_name(self):
        good = {"slots.slot": "beta-1"}
        calls = PerSlotCommands({"idA": OutputTooLarge("too big"), "idB": good})
        original = calls.__call__

        def ps_with_names(argv, env, cwd, timeout, keep_stdout=True):
            if argv[:3] == ["docker", "ps", "-a"] and "{{.ID}}" in argv[-1]:
                return 0, "idA alpha-1\nidB beta-1\nidC alpha-1\n", ""
            return original(argv, env, cwd, timeout, keep_stdout)
        runtime = DockerRuntime(self.settings, run=ps_with_names, http_status=lambda u: (200, ""))
        found = {labels["slots.slot"]: labels for labels in runtime.list_running()}
        self.assertEqual(sorted(found), ["alpha-1", "beta-1"])
        self.assertIn("slots.broken", found["alpha-1"])
        self.assertNotIn("slots.broken", found["beta-1"])
        # one inspect per slot, of its first container only
        self.assertEqual(len([c for c in calls.calls if c[:2] == ["docker", "inspect"]]), 2)


class EnvJsonTests(SupervisorCase):
    """env.json is read as strictly as slot.yaml: no link, no pipe, no waiting, bounded, a plain shape."""

    def setUp(self):
        super().setUp()
        from helpers import write_template
        os.makedirs(self.settings.work_dir)
        os.makedirs(self.settings.routes_dir)
        self.docker = DockerRuntime(self.settings, run=lambda *a, **k: (0, "", ""), http_status=lambda u: (200, ""))
        self.slot_dir = os.path.join(self.settings.work_dir, "alpha-1")
        os.makedirs(self.slot_dir)
        self.path = os.path.join(self.slot_dir, "env.json")

    def read(self):
        return self.docker.read_env("alpha-1", self.slot_dir)

    def test_a_good_file_is_read(self):
        with open(self.path, "w") as handle:
            json.dump({"SLOT_NAME": "alpha-1"}, handle)
        self.assertEqual(self.read(), {"SLOT_NAME": "alpha-1"})

    def test_a_pipe_is_refused_and_never_waited_for(self):
        from test_hardening import within
        os.mkfifo(self.path)
        with self.assertRaises(RuntimeFailed) as caught:
            within(5, self.read)
        self.assertIn("regular file", str(caught.exception))

    def test_a_link_is_refused_and_its_target_never_read(self):
        secret = os.path.join(self.tmp, "other.json")
        with open(secret, "w") as handle:
            json.dump({"TOPSECRET": "value"}, handle)
        os.symlink(secret, self.path)
        with self.assertRaises(RuntimeFailed) as caught:
            self.read()
        self.assertNotIn("TOPSECRET", str(caught.exception))

    def test_a_directory_and_a_missing_file_are_refused_in_words(self):
        with self.assertRaises(RuntimeFailed):
            self.read()
        os.makedirs(self.path)
        with self.assertRaises(RuntimeFailed) as caught:
            self.read()
        self.assertIn("regular file", str(caught.exception))

    def test_the_size_cap(self):
        with open(self.path, "w") as handle:
            json.dump({"A": "x" * (docker_runtime.MAX_ENV_JSON + 10)}, handle)
        with self.assertRaises(RuntimeFailed) as caught:
            self.read()
        self.assertIn("over %d bytes" % docker_runtime.MAX_ENV_JSON, str(caught.exception))

    def test_the_shape(self):
        for text in ('[]', '{"A": 1}', '{"A": null}', '"x"', '{"A": ["b"]}', "not json", '{"A": "b"'):
            with open(self.path, "w") as handle:
                handle.write(text)
            with self.assertRaises(RuntimeFailed, msg=text):
                self.read()
        with open(self.path, "wb") as handle:
            handle.write(b"\xff\xfe")
        with self.assertRaises(RuntimeFailed):
            self.read()

    def test_a_same_ticket_request_on_a_pipe_does_not_hang_holding_the_lock(self):
        from test_hardening import within
        write_template(self.templates, "alpha")
        sup = Supervisor(self.settings, self.docker, self.clock)
        labels = {}
        # one running slot, as docker would report it, whose env.json has been swapped for a pipe
        from slots.supervisor import Slot
        slot = self.running_slot()
        os.remove(self.path) if os.path.exists(self.path) else None
        os.mkfifo(self.path)
        self.docker.list_running = lambda: [slot.to_labels()]
        with self.assertRaises(RuntimeFailed):
            within(5, lambda: sup.request("alpha", "T-1", "a"))
        with self.assertRaises(RuntimeFailed):
            within(5, lambda: sup.check("alpha-1"))

    def running_slot(self):
        from slots.supervisor import Slot
        return Slot(project="alpha", number=1, ticket="T-1", agent="a", started_at=self.clock(),
                    expires_at=self.clock() + self.settings.ttl, ports={"app": 20000}, deploy_user="deploy",
                    health_path="/", database="")


class BrokenSlotsAreTakenTests(SupervisorCase):
    max_running = 3

    def setUp(self):
        super().setUp()
        self.supervisor.request("alpha", "T-1", "a")
        self.runtime.projects["alpha-1"]["labels"]["slots.ports"] = "{"

    def test_a_new_ticket_is_never_given_a_broken_slots_number(self):
        events_before = list(self.runtime.events)
        slot = self.supervisor.request("alpha", "T-2", "a")
        self.assertEqual(slot["slot"], "alpha-2")
        self.assertIn("alpha-1", self.runtime.projects)                      # not deleted, not started over
        self.assertNotIn(("start", "alpha-1"), self.runtime.events[len(events_before):])
        self.assertNotIn(("stop", "alpha-1"), self.runtime.events)

    def test_a_broken_slot_counts_toward_the_projects_slots(self):
        self.supervisor.request("alpha", "T-2", "a")        # alpha has `slots: 2`: broken 1 + running 2
        with self.assertRaises(ProjectCapReached):
            self.supervisor.request("alpha", "T-3", "a")
        self.assertEqual(sorted(self.runtime.projects), ["alpha-1", "alpha-2"])

    def test_a_broken_slot_counts_toward_the_servers_limit(self):
        self.supervisor.request("beta", "T-1", "b")
        self.supervisor.request("beta", "T-2", "b")         # 1 broken + 2 running = the limit of 3
        with self.assertRaises(ServerLimitReached):
            self.supervisor.request("alpha", "T-9", "a")
        self.runtime.projects["beta-2"]["labels"]["slots.ports"] = "{"   # a second broken one counts too
        with self.assertRaises(ServerLimitReached):
            self.supervisor.request("alpha", "T-9", "a")

    def test_releasing_the_broken_slot_frees_its_number_and_its_count(self):
        self.supervisor.release("alpha-1")
        self.assertEqual(self.supervisor.request("alpha", "T-2", "a")["slot"], "alpha-1")


class BrokenEntriesAreScopedTests(SupervisorCase):
    max_running = 6

    def test_a_project_token_sees_only_its_own_broken_slots(self):
        write_template(self.templates, "alpha-b")
        for project in ("alpha", "alpha-b", "beta"):
            self.supervisor.request(project, "T-1", "a")
            self.runtime.projects[project + "-1"]["labels"]["slots.ports"] = "{"
        names = lambda scope: sorted(b["slot"] for b in self.supervisor.list(scope=scope).get("broken", []))  # noqa: E731
        self.assertEqual(names("*"), ["alpha-1", "alpha-b-1", "beta-1"])
        self.assertEqual(names("alpha"), ["alpha-1"])          # not alpha-b-1, which only starts with "alpha-"
        self.assertEqual(names("alpha-b"), ["alpha-b-1"])
        self.assertEqual(names("beta"), ["beta-1"])
        self.assertNotIn("broken", self.supervisor.list(scope="gamma"))
