"""A store kept by the version with "Rundowns to read" (W-H9, removed by W-H11) opens and draws the view.

W-H9's switch was never on anywhere real, so no such press exists; but a store that holds what it kept (its switch row, its
`rundown_list` table, a press of its kind, held or done) must open cleanly and must not break the view.
"""
import os
import sqlite3

import helpers
from qa import presses, switches
from qa.store import Store
from test_view_page import HOST, PageCase, row

OLD_TABLE = """create table if not exists rundown_list (
    id integer primary key check (id = 1), read_at real, body text, problem text not null default '', tried_at real, label_asked_at real)"""


class OldSwitchRowTest(helpers.Workspace):
    def test_a_stored_rundowns_switch_row_is_deleted_when_the_store_is_opened(self):
        path = os.path.join(self.data, "one.sqlite3")
        Store(path)
        with sqlite3.connect(path) as conn:
            conn.execute("insert into feature_switches (name, state) values ('rundowns', 1)")
        self.assertIsNone(switches.find("rundowns"))
        with self.assertLogs("qa", level="INFO") as logged:
            Store(path)
        self.assertTrue(any("rundowns" in line for line in logged.output), logged.output)
        with sqlite3.connect(path) as conn:
            self.assertEqual(conn.execute("select name from feature_switches where name = 'rundowns'").fetchall(), [])


class OldStoreTest(PageCase):
    def test_an_old_rundown_list_and_rundown_presses_leave_the_view_whole(self):
        self.board.rows_by_label = {"label-1": [row(1)]}
        self.page()
        store = self.registry_project().store
        with sqlite3.connect(store.path) as conn:
            conn.execute(OLD_TABLE)
            conn.execute("insert into rundown_list (id, read_at, body) values (1, 1, '[{\"id\": \"id-9\"}]')")
        done = store.record_press(ticket="id-9", round="rundown", since=1.0, kind="rundown", username="alice",
                                  now=self.clock() - 600, commit="", identifier="ACM-9", title="Closed one", project_id="p1")
        store.finish_press(done, "done", presses.ENDED_LANDED)
        held = store.record_press(ticket="id-8", round="rundown", since=1.0, kind="rundown", username="alice",
                                  now=self.clock() - 300, commit="", identifier="ACM-8", title="Held one", project_id="p1")
        store.mark_unconfirmed(held, gave_up_at=self.clock() - 290, answer="the update: no answer after 30 s")
        Store(store.path)                                   # opened again, as at a restart
        self.clock.forward(60)
        text = self.page()
        self.assertIn("ACM-1", text)
        self.fake.run_behind()
        self.clock.forward(60)
        text = self.page()
        self.assertIn("ACM-1", text)
        self.assertEqual(self.client.get("/section?key=t-ACM-8&held=1", HOST).status in (200, 404), True)
