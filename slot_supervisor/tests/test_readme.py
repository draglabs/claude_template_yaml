"""The README says what is true: no refused example, and the lines a builder must copy."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
README = " ".join(open(os.path.join(ROOT, "README.md"), encoding="utf-8").read().split())  # one line: wrapping is not content


class ReadmeTests(unittest.TestCase):
    def test_no_example_shows_the_upstream_host_as_a_name(self):
        self.assertNotIn('"SLOT_UPSTREAM_HOST": "localhost"', README)
        self.assertNotIn("http://localhost:20000", README)
        for match in re.finditer(r'"SLOT_UPSTREAM_HOST": "([^"]*)"', README):
            self.assertRegex(match.group(1), r"^\d+\.\d+\.\d+\.\d+$")

    def test_the_app_port_line_an_override_must_use_is_written_out(self):
        self.assertIn('"${SLOT_UPSTREAM_HOST}:${SLOT_PORT_APP}:${SLOT_INTERNAL_PORT}"', README)
        self.assertIn("every interface", README)

    def test_the_deploy_command_passes_both_env_files(self):
        self.assertIn("project_env_file", README)
        self.assertIn("--env-file <env_file> --env-file <project_env_file>", README)

    def test_the_placeholder_port_variable_is_a_setting_and_not_in_the_code(self):
        self.assertIn("SLOTS_PLACEHOLDER_PORT_ENV", README)
        for name in os.listdir(os.path.join(ROOT, "slots")):
            if name.endswith(".py"):
                text = open(os.path.join(ROOT, "slots", name), encoding="utf-8").read()
                self.assertNotIn("WHOAMI", text, name)
        env_example = open(os.path.join(ROOT, "systemd", "env.example"), encoding="utf-8").read()
        self.assertIn("SLOTS_PLACEHOLDER_PORT_ENV=", env_example)
        self.assertIn("SLOTS_UPSTREAM_HOST=", env_example)

    def test_what_is_still_unproven_and_what_is_known(self):
        section = README[README.index("## Not yet proven"):README.index("## Not built")]
        for phrase in ("5.5.1", "exec -T <service>", "needs", "5.7.0"):
            self.assertIn(phrase, section)

    def test_the_tab_rule_and_the_ipv4_rule_are_stated(self):
        self.assertIn("a tab is carried", README)
        self.assertIn("IPv4", README)
        self.assertIn("0.0.0.0", README)

    def test_a_broken_slot_is_counted_and_its_ports_are_not_promised(self):
        self.assertIn("counts toward the project's `slots` and the server's limit", README)
        self.assertIn("may be handed a broken slot's ports", README)
        self.assertIn("fails loudly until the broken slot is released", README)
        self.assertNotIn("does not stop `list`, `request`, `release` or `reap` for the others", README)

    def test_slots_started_before_this_change_and_the_label_limit_are_said(self):
        self.assertIn("A slot started before this change has no `env.json`", README)
        self.assertIn("`check` and a same-ticket `request` fail until the slot is reset, released or expires", README)
        self.assertIn("a builder's own deploy can set labels on its containers", README)

    def test_the_worst_accepted_health_wait_is_stated(self):
        self.assertIn("at most 600 s", README)
        self.assertIn("the default command timeout", README)
