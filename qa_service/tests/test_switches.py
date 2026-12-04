"""Feature switches: the one list, the one call, per project in its store, switched on the settings page."""
import logging
import os
import re
import sqlite3
import threading

import helpers
import switch_help
from qa import switches, wsgi
from qa.store import Store
from qa.web import Response
from settings_case import ALPHA, COOKIE, PW_ALICE, PW_BOB, SettingsCase

OTHER = "qa.beta.example.test"
NAME = "made-up-feature"


class ListTest(SettingsCase):
    def test_every_switch_on_the_shipped_list_is_well_formed(self):
        switches.check(switches.SWITCHES)
        for one in switches.SWITCHES:
            self.assertRegex(one.name, r"^[a-z][a-z0-9-]*$")
            self.assertTrue(one.sentence.strip())
            self.assertRegex(one.item, r"^W-[A-Z0-9]+$")
            self.assertRegex(one.added, r"^\d{4}-\d{2}-\d{2}$")

    def test_a_list_that_is_not_well_formed_is_refused_at_once(self):
        good = switches.Switch("one", "A sentence.", "W-H5", "2026-12-03")
        for bad in ([good, good],
                    [switches.Switch("Not A Name", "A sentence.", "W-H5", "2026-12-03")],
                    [switches.Switch("one", " ", "W-H5", "2026-12-03")],
                    [switches.Switch("one", "A sentence.", "H5", "2026-12-03")],
                    [switches.Switch("one", "A sentence.", "W-H5", "3 December")],
                    [switches.Switch("one", "A sentence.", "W-H5", "2026-13-40")]):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    switches.check(bad)

    def test_asking_for_a_name_not_on_the_list_is_an_error_never_off_and_the_name_is_logged(self):
        project = self.registry.by_host(ALPHA)
        with self.assertLogs("qa", level="ERROR") as logged:
            with self.assertRaises(switches.UndeclaredSwitch):
                switches.is_on(project, "no-such-switch")
        self.assertIn("no-such-switch", "\n".join(logged.output))

    def test_a_declared_switch_is_off_until_it_is_switched_on(self):
        project = self.registry.by_host(ALPHA)
        with switch_help.declared(NAME):
            self.assertFalse(switches.is_on(project, NAME))
            project.store.set_switch(NAME, True)
            self.assertTrue(switches.is_on(project, NAME))
        with self.assertRaises(switches.UndeclaredSwitch):
            switches.is_on(project, NAME)          # off the list once the block ends, though still stored

    def test_the_helper_runs_a_check_with_the_switch_off_and_then_on_and_leaves_it_as_it_was(self):
        project = self.registry.by_host(ALPHA)
        seen = []
        with switch_help.declared(NAME):
            switch_help.each_state(self, project, NAME, lambda on: seen.append((on, switches.is_on(project, NAME))))
            self.assertFalse(switches.is_on(project, NAME))
        self.assertEqual(seen, [(False, False), (True, True)])

    def test_the_helper_refuses_a_name_already_declared(self):
        with switch_help.declared(NAME):
            with self.assertRaises(AssertionError):
                with switch_help.declared(NAME):
                    pass


class StoreTest(helpers.Workspace):
    def test_a_stored_switch_no_longer_on_the_list_is_cleaned_up_at_open_and_said_once(self):
        path = os.path.join(self.data, "one.sqlite3")
        with switch_help.declared(NAME), switch_help.declared("kept-feature"):
            store = Store(path)
            store.set_switch(NAME, True)
            store.set_switch("kept-feature", True)
        with switch_help.declared("kept-feature"):
            with self.assertLogs("qa", level="INFO") as logged:
                Store(path)
            lines = [line for line in logged.output if "switch" in line]
            self.assertEqual(len(lines), 1, logged.output)
            self.assertIn(NAME, lines[0])
            self.assertNotIn("kept-feature", lines[0])
            with sqlite3.connect(path) as conn:
                self.assertEqual(conn.execute("select name, state from feature_switches").fetchall(), [("kept-feature", 1)])
            with self.assertLogs("qa", level="INFO") as again:
                logging.getLogger("qa").info("opened again")      # assertLogs needs one line; the next open adds none
                Store(path)
            self.assertEqual(again.output, ["INFO:qa:opened again"])


class PageTest(SettingsCase):
    def setUp(self):
        super().setUp()
        self.add_project("beta", users={"alice": helpers.hash_for(PW_ALICE)}, pressers=["alice"])
        self.registry = self.load_registry()
        self.app = wsgi.App(self.registry, self.clock, self.fake.services)
        self.client = helpers.Client(self.app)
        self.sign_in()

    def switch(self, name, state, host=ALPHA, **kw):
        session = self.registry.by_host(host).store.find_session(self.client.jars[host][COOKIE], host, self.clock())
        return self.client.post("/settings/switch", host, {"name": name, "state": state, "csrf_token": session.csrf}, **kw)

    def section(self, text):
        return text.split("<h2>Feature switches</h2>", 1)[1].split("<h2>", 1)[0]

    def test_with_no_switch_declared_the_section_says_so_in_one_line(self):
        with switch_help.none_declared():
            text = self.client.get("/settings", ALPHA).text
        self.assertIn("No feature switch is declared in this version of the service.", self.section(text))
        self.assertNotIn("<form", self.section(text))

    def test_a_presser_switches_one_on_and_off_and_the_next_request_answers_from_the_one_call(self):
        alpha = self.registry.by_host(ALPHA)
        with switch_help.declared(NAME, sentence="Draws a made-up box on the view."):
            section = self.section(self.client.get("/settings", ALPHA).text)
            self.assertIn(NAME, section)
            self.assertIn("Draws a made-up box on the view.", section)
            self.assertIn("Off.", section)
            self.assertIn('value="on"', section)
            self.assertNotIn("style=", section)

            self.clock.forward(60)
            response = self.switch(NAME, "on")
            self.assertEqual(response.status, 200)
            self.assertIn("frame-ancestors 'none'", response.header("Content-Security-Policy"))
            self.assertIn("The switch %s is on." % NAME, response.text)
            self.assertIn("On.", self.section(response.text))

            answered = []
            thread = threading.Thread(target=lambda: answered.append(switches.is_on(self.registry.by_host(ALPHA), NAME)))
            thread.start()
            thread.join()
            self.assertEqual(answered, [True])
            self.assertTrue(switches.is_on(alpha, NAME))
            self.assertFalse(switches.is_on(self.registry.by_host(OTHER), NAME))       # the other project's is its own

            record = self.client.get("/settings", ALPHA).text.split("<h2>The record</h2>", 1)[1]
            self.assertIn("feature switch %s: on" % NAME, record)
            self.assertIn("alice", record)
            self.assertEqual(alpha.store.load_changes(1)[0].what, "feature switch %s: on" % NAME)

            self.switch(NAME, "off")
            self.assertFalse(switches.is_on(alpha, NAME))
            self.assertEqual([row.what for row in alpha.store.load_changes(2)],
                             ["feature switch %s: off" % NAME, "feature switch %s: on" % NAME])

    def test_one_projects_page_and_call_are_untouched_by_anothers_switch(self):
        with switch_help.declared(NAME):
            self.sign_in(host=OTHER)
            self.switch(NAME, "on", host=OTHER)
            self.assertTrue(switches.is_on(self.registry.by_host(OTHER), NAME))
            self.assertFalse(switches.is_on(self.registry.by_host(ALPHA), NAME))
            self.assertIn("Off.", self.section(self.client.get("/settings", ALPHA).text))
            self.assertEqual(self.registry.by_host(ALPHA).store.load_changes(5), [])

    def test_switching_to_the_state_it_already_has_changes_nothing_and_records_nothing(self):
        with switch_help.declared(NAME):
            response = self.switch(NAME, "off")
            self.assertEqual(response.status, 200)
            self.assertIn("already off", response.text)
            self.assertEqual(self.store().load_changes(5), [])

    def test_a_forged_post_naming_a_switch_not_on_the_list_or_another_value_is_refused_in_words(self):
        with switch_help.declared(NAME):
            for name, state in (("no-such-switch", "on"), (NAME, "yes"), (NAME, ""), ("", "on"), (NAME + "\n", "on")):
                with self.subTest(name=name, state=state):
                    response = self.switch(name, state)
                    self.assertEqual(response.status, 400)
                    self.assertIn("Nothing was changed.", response.text)
                    self.assertFalse(switches.is_on(self.store_project(), NAME))
            missing = self.client.post("/settings/switch", ALPHA, {"csrf_token": self.csrf()})
            self.assertEqual(missing.status, 400)
            self.assertEqual(self.store().load_changes(5), [])

    def store_project(self):
        return self.registry.by_host(ALPHA)

    def test_a_user_who_is_not_a_presser_is_refused_and_nothing_changes(self):
        with switch_help.declared(NAME):
            self.sign_in("bob", PW_BOB)
            response = self.switch(NAME, "on")
            self.assertEqual(response.status, 403)
            self.assertFalse(switches.is_on(self.store_project(), NAME))
            self.assertEqual(self.store().load_changes(5), [])

    def test_without_the_form_token_or_from_elsewhere_it_is_refused(self):
        with switch_help.declared(NAME):
            self.assertEqual(self.client.post("/settings/switch", ALPHA, {"name": NAME, "state": "on"}).status, 403)
            self.assertEqual(self.switch(NAME, "on", origin="https://evil.example.test").status, 403)
            self.client.jars[ALPHA].pop(COOKIE)
            self.assertEqual(self.client.post("/settings/switch", ALPHA, {"name": NAME, "state": "on", "csrf_token": "x"}).status, 403)
            self.assertFalse(switches.is_on(self.store_project(), NAME))

    def test_a_stale_stored_name_is_never_shown_or_on(self):
        with switch_help.declared("gone-feature"):
            self.store().set_switch("gone-feature", True)
        with switch_help.declared(NAME):
            section = self.section(self.client.get("/settings", ALPHA).text)
        self.assertNotIn("gone-feature", section)
        with self.assertRaises(switches.UndeclaredSwitch):
            switches.is_on(self.store_project(), "gone-feature")

    def test_the_very_next_request_on_another_thread_does_what_the_switch_now_says_and_only_on_its_project(self):
        path = "/test-asks-a-switch"
        wsgi.ROUTES[path] = {"GET": lambda request: Response.html(str(switches.is_on(request.project, NAME)))}
        self.addCleanup(wsgi.ROUTES.pop, path)
        with switch_help.declared(NAME):
            self.assertEqual(self.client.get(path, ALPHA).text, "False")
            self.switch(NAME, "on")
            answered = []
            thread = threading.Thread(target=lambda: answered.append(self.client.get(path, ALPHA).text))
            thread.start()
            thread.join()
            self.assertEqual(answered, ["True"])
            self.assertEqual(self.client.get(path, OTHER).text, "False")
            self.switch(NAME, "off")
            self.assertEqual(self.client.get(path, ALPHA).text, "False")

    def test_an_undeclared_name_asked_inside_a_request_is_the_ordinary_error_page_and_the_name_is_logged(self):
        path = "/test-asks-an-undeclared-switch"
        wsgi.ROUTES[path] = {"GET": lambda request: Response.html(str(switches.is_on(request.project, "never-declared")))}
        self.addCleanup(wsgi.ROUTES.pop, path)
        with self.assertLogs("qa", level="ERROR") as logged:
            response = self.client.get(path, ALPHA)
        self.assertEqual(response.status, 500)
        self.assertIn("Something went wrong.", response.text)
        self.assertTrue(any("never-declared" in line for line in logged.output), logged.output)
        self.assertIsNone(re.search(r"\bFalse\b", response.text))
