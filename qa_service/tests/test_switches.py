"""Feature switches: the one list, the one call, per project in its store, switched on the settings page."""
import logging
import os
import re
import sqlite3
import threading
from unittest import mock

from markupsafe import escape

import helpers
import switch_help
from qa import switches, wsgi
from qa.store import Store
from qa.web import Response
from settings_case import ALPHA, COOKIE, PW_ALICE, PW_BOB, SettingsCase

OTHER = "qa.beta.example.test"
NAME = "made-up-feature"


class ListTest(SettingsCase):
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

    def test_the_helper_runs_a_check_with_the_switch_off_and_then_on_and_leaves_it_as_it_was(self):
        project = self.registry.by_host(ALPHA)
        seen = []
        with switch_help.declared(NAME):
            switch_help.each_state(self, project, NAME, lambda on: seen.append((on, switches.is_on(project, NAME))))
            self.assertFalse(switches.is_on(project, NAME))
        self.assertEqual(seen, [(False, False), (True, True)])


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


class LanesRowTest(helpers.Workspace):
    def test_a_store_that_kept_the_lanes_switch_on_or_off_opens_clean(self):
        # W-J16: the live stores hold `lanes` (off, or on where it was tried); the install drops the row and draws the lanes regardless.
        for state in (1, 0):
            path = os.path.join(self.data, "lanes-%d.sqlite3" % state)
            Store(path)
            with sqlite3.connect(path) as conn:
                conn.execute("insert into feature_switches (name, state) values ('lanes', ?)", (state,))
            with self.assertLogs("qa", level="INFO"):
                Store(path)
            with sqlite3.connect(path) as conn:
                self.assertEqual(conn.execute("select name from feature_switches").fetchall(), [])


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

    def headings(self, text):
        return re.findall(r"<(h[1-3])>([^<]*)</h[1-3]>", text)

    def test_for_a_presser_the_feature_switches_are_the_first_section_of_the_page(self):
        for label, declaring in (("one declared", lambda: switch_help.declared(NAME)), ("none declared", switch_help.none_declared)):
            with self.subTest(label), declaring():
                text = self.client.get("/settings", ALPHA).text
                headings = self.headings(text)
                self.assertEqual(headings[0][0], "h1")
                self.assertEqual(headings[1], ("h2", "Feature switches"))
                self.assertEqual([tag for tag, _ in headings].count("h1"), 1)
                self.assertNotIn("<form", text.split("<h2>Feature switches</h2>", 1)[0])
                self.assertEqual(headings[-1], ("h2", "The record"))

    def test_a_viewer_sees_what_a_viewer_saw_before_and_nothing_of_the_switches(self):
        with switch_help.declared(NAME, sentence="Draws a made-up box on the view."):
            self.sign_in("bob", PW_BOB)
            page = self.client.get("/settings", ALPHA)
        self.assertEqual(page.status, 403)
        self.assertIn("You may not use this page.", page.text)
        for hidden in ("Feature switches", NAME, "Draws a made-up box", "/settings/switch"):
            self.assertNotIn(hidden, page.text)

    def test_the_form_at_the_top_of_the_page_switches_it_and_the_answer_and_a_new_token_stay_above_the_section(self):
        with switch_help.declared(NAME):
            form = dict(re.findall(r'name="([^"]+)" value="([^"]*)"', self.section(self.client.get("/settings", ALPHA).text)))
            response = self.client.post("/settings/switch", ALPHA, form)
            self.assertEqual(response.status, 200)
            self.assertTrue(switches.is_on(self.store_project(), NAME))
            self.assertEqual(self.headings(response.text)[1], ("h2", "Feature switches"))
            self.assertIn("The switch %s is on." % NAME, response.text.split("<h2>Feature switches</h2>", 1)[0])
            self.assertIn('id="new-token"', self.act("token", {}).text.split("<h2>Feature switches</h2>", 1)[0])

    def test_with_no_switch_declared_the_section_says_so_in_one_line(self):
        with switch_help.none_declared():
            text = self.client.get("/settings", ALPHA).text
        self.assertIn("No feature switch is declared in this version of the service.", self.section(text))
        self.assertNotIn("<form", self.section(text))

    def test_the_shipped_list_holds_the_lane_filter_and_the_section_first_lists_it(self):
        # W-J16 emptied the list (`lanes` was the last); W-J23 adds `lane-tag-filter`, off until a presser switches it on.
        self.assertEqual(switches.names(), ["lane-tag-filter"])
        text = self.client.get("/settings", ALPHA).text
        self.assertEqual(self.headings(text)[1], ("h2", "Feature switches"))
        self.assertIn(str(escape(switches.find("lane-tag-filter").sentence)), self.section(text))
        self.assertNotIn("No feature switch is declared", self.section(text))

    def test_the_intro_says_nothing_of_how_soon_the_view_follows_a_switch(self):
        # W-J16: that sentence went with the last switch (the lists' floor is the view's own business).
        with switch_help.declared(NAME):
            self.assertNotIn("The view follows a switch", self.section(self.client.get("/settings", ALPHA).text))

    def test_a_presser_switches_one_on_and_off_and_each_change_is_in_the_record(self):
        alpha = self.registry.by_host(ALPHA)
        with switch_help.declared(NAME, sentence="Draws a made-up box on the view."):
            section = self.section(self.client.get("/settings", ALPHA).text)
            self.assertIn(NAME, section)
            self.assertIn("Draws a made-up box on the view.", section)
            self.assertIn("Off.", section)
            self.assertNotIn("style=", section)

            self.clock.forward(60)
            response = self.switch(NAME, "on")
            self.assertEqual(response.status, 200)
            self.assertIn("The switch %s is on." % NAME, response.text)
            self.assertIn("On.", self.section(response.text))

            self.assertTrue(switches.is_on(alpha, NAME))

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
            for name, state in (("no-such-switch", "on"), (NAME, "yes")):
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

    def test_when_the_store_cannot_be_written_it_says_so_and_the_switch_is_not_changed(self):
        with switch_help.declared(NAME):
            with mock.patch.object(Store, "set_switch", side_effect=sqlite3.OperationalError("disk I/O error")):
                with self.assertLogs("qa", level="ERROR"):
                    response = self.switch(NAME, "on")
            self.assertEqual(response.status, 500)
            self.assertIn("the switch was not changed", response.text)
            self.assertIn("Off.", self.section(response.text))
            self.assertFalse(switches.is_on(self.store_project(), NAME))
            self.assertEqual(self.store().load_changes(5), [])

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
        with self.assertLogs("qa", level="ERROR"):
            with self.assertRaises(switches.UndeclaredSwitch):
                switches.is_on(self.store_project(), "never-declared")
        with self.assertLogs("qa", level="ERROR") as logged:
            response = self.client.get(path, ALPHA)
        self.assertEqual(response.status, 500)
        self.assertIn("Something went wrong.", response.text)
        self.assertTrue(any("never-declared" in line for line in logged.output), logged.output)
        self.assertIsNone(re.search(r"\bFalse\b", response.text))
