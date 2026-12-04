"""The view's tickets under one tab per board project, the Planning project's last; the tab in the address. Through the WSGI app
against the fake board. Every value is made up; nothing opens a connection."""
import html
import re
from urllib.parse import quote

from markupsafe import escape

import test_view_page as tv
from qa import tabs
from qa.store import PressRow
from test_notes_presses import Case, L1, L2, OTHER, fresh, section, prow

PLAN = "planning"


def panels(text):
    """{tab id: (is hidden, the panel's markup)} from the page, in the order drawn."""
    found = {}
    marks = list(re.finditer(r'<div class="qa-panel" id="qa-tab-\d+" data-qa-panel="([^"]*)"( hidden)?>', text))
    end_of_all = text.index("<h2>What was tested</h2>")
    for index, mark in enumerate(marks):
        stop = marks[index + 1].start() if index + 1 < len(marks) else end_of_all
        found[html.unescape(mark.group(1))] = (bool(mark.group(2)), text[mark.end():stop])
    return found


def links(text):
    """[(tab id, label with its count, href, current)] of the tab row, in order."""
    nav = re.search(r'<nav class="qa-tabs".*?</nav>', text, re.S).group(0)
    return [(html.unescape(i), re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)).strip(), html.unescape(href), "aria-current" in attrs)
            for href, i, attrs, body in re.findall(r'<a href="([^"]*)" data-qa-tab="([^"]*)"([^>]*)>(.*?)</a>', nav, re.S)]


def project(n, pid, **extra):
    return fresh(n, L1, projectId=pid, **extra)


class TabsCase(Case):
    def setUp(self):
        super().setUp()
        self.board.project_names = {"p1": "App", "pp": "Planning", "p2": "Website", "p3": "Website", "p4": "Planning"}

    def waiting(self, *rows, planning=True):
        self.board.rows_by_label = {"label-1": [r for r in rows if r["labels"] == [L1]], "label-2": [r for r in rows if r["labels"] == [L2]],
                                    "label-4": [prow(20)] if planning else []}
        for one in rows:
            self.board.issues[one["id"]] = dict(one, labelIds=[one["labels"][0]["id"]], status="blocked", assigneeAgentId="a-builder")


class TabRowTest(TabsCase):
    def test_one_tab_for_each_project_with_a_ticket_waiting_named_as_the_board_names_it_with_its_count_and_planning_last(self):
        self.waiting(project(1, "p1", updatedAt="2026-12-01T10:00:00Z"), project(2, "p1", updatedAt="2026-12-01T11:00:00Z"),
                     project(3, "p2", updatedAt="2026-12-01T12:00:00Z"))
        row = links(self.page())
        self.assertEqual([(one[0], one[1]) for one in row], [("p-p1", "App 2 waiting"), ("p-p2", "Website 1 waiting"), (PLAN, "Planning 1 waiting")])

    def test_planning_is_always_shown_and_last_even_with_nothing_waiting_anywhere(self):
        self.waiting(planning=False)
        text = self.page()
        self.assertEqual([(one[0], one[1]) for one in links(text)], [(PLAN, "Planning 0 waiting")])
        self.assertIn("Nothing is waiting for you.", text)
        self.assertIn("New Ticket", panels(text)[PLAN][1])

    def test_with_only_a_planning_ticket_waiting_the_page_does_not_say_that_nothing_is_waiting_above_a_tab_that_counts_one(self):
        self.waiting(planning=True)
        text = self.page()
        self.assertEqual([one[1] for one in links(text)], ["Planning 1 waiting"])
        self.assertNotIn("Nothing is waiting for you", text)
        self.assertIn("No ticket carries fdr_qa_1 or fdr_qa_2.", text)
        self.assertIn("A planning ticket is waiting", text)

    def test_a_planning_ticket_that_is_pressed_and_has_left_is_not_waiting_so_the_page_still_says_no_ticket_carries_the_labels(self):
        self.waiting(planning=True)
        self.page()
        self.post("/press", ticket="id-20", kind="write", inplace=True)
        self.board.rows_by_label["label-4"] = []
        self.clock.forward(30)
        self.page()
        self.fake.run_behind()
        text = self.page()
        self.assertIn('id="acts-t-ACM-20"', panels(text)[PLAN][1])                # its section is kept, pressed
        self.assertEqual([one[1] for one in links(text)], ["Planning 0 waiting"])
        self.assertIn("Nothing is waiting for you.", text)
        self.assertNotIn("A planning ticket is waiting", text)

    def test_the_planning_tab_holds_the_planning_tickets_and_the_new_ticket_box_and_no_other_tab_does(self):
        self.waiting(project(1, "p1"))
        found = panels(self.page())
        self.assertIn("ACM-20", found[PLAN][1])
        self.assertIn("New Ticket", found[PLAN][1])
        self.assertNotIn("ACM-20", found["p-p1"][1])
        self.assertNotIn("New Ticket", found["p-p1"][1])
        self.assertNotIn('id="note-new"', found["p-p1"][1])

    def test_every_ticket_is_in_exactly_one_panel(self):
        self.waiting(project(1, "p1"), project(3, "p2"), fresh(4, L2, projectId="p1"), project(5, ""), project(6, "p-missing"))
        text = self.page()
        for identifier in ("ACM-1", "ACM-3", "ACM-4", "ACM-5", "ACM-6", "ACM-20"):
            holders = [i for i, (_, body) in panels(text).items() if 'id="acts-t-%s"' % identifier in body]
            self.assertEqual(len(holders), 1, (identifier, holders))
            self.assertEqual(text.count('id="acts-t-%s"' % identifier), 1)

    def test_two_projects_with_one_name_are_two_tabs_and_a_project_named_like_planning_is_not_the_planning_tab(self):
        self.board.project_names["p3"] = "Website"
        self.waiting(project(1, "p2"), project(2, "p3"), project(3, "p4"))
        row = links(self.page())
        self.assertEqual([one[0] for one in row], ["p-p4", "p-p2", "p-p3", PLAN])         # by name, then id; Planning last whatever its name
        self.assertEqual([one[1] for one in row], ["Planning 1 waiting", "Website 1 waiting", "Website 1 waiting", "Planning 1 waiting"])
        self.assertEqual(len({one[2] for one in row}), 4)

    def test_a_board_project_whose_id_is_the_word_planning_or_unknown_is_its_own_tab_not_a_reserved_one(self):
        self.board.project_names.update({"planning": "Odd", "unknown": "Odder"})
        self.waiting(project(1, "planning"), project(2, "unknown"))
        self.assertEqual([one[0] for one in links(self.page())], ["p-planning", "p-unknown", PLAN])

    def test_a_ticket_in_the_planning_project_goes_in_the_planning_tab(self):
        self.waiting(project(1, "pp"))
        found = panels(self.page())
        self.assertEqual(list(found), [PLAN])
        self.assertIn("ACM-1", found[PLAN][1])

    def test_a_ticket_with_no_project_or_a_project_the_board_gave_no_name_is_in_a_tab_that_says_so_never_dropped(self):
        self.waiting(project(1, ""), project(2, "p-gone"))
        text = self.page()
        row = links(text)
        self.assertEqual([(one[0], one[1]) for one in row], [("unknown", "Project not known 2 waiting"), (PLAN, "Planning 1 waiting")])
        self.assertIn("ACM-1", panels(text)["unknown"][1])
        self.assertIn("ACM-2", panels(text)["unknown"][1])

    def test_a_project_id_that_cannot_be_written_in_an_address_puts_its_ticket_in_the_unknown_tab_never_a_500(self):
        bad = "p\ud800x"
        self.board.project_names[bad] = "Broken id"
        self.waiting(project(1, bad))
        text = self.page()
        self.assertEqual([(one[0], one[1]) for one in links(text)], [("unknown", "Project not known 1 waiting"), (PLAN, "Planning 1 waiting")])
        self.assertIn("ACM-1", panels(text)["unknown"][1])

    def test_a_ticket_whose_project_id_cannot_be_written_can_be_pressed_and_its_section_stays_under_project_not_known(self):
        bad = "a\ud800b"
        self.board.project_names[bad] = "Broken id"
        self.waiting(project(1, bad), project(3, "p2"))
        self.page()
        response = self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertEqual(response.status, 200)
        self.assertEqual(len(self.board.writes), 1)                                  # it landed: the board was written
        self.assertEqual(self.registry_store().live_press("id-1", "1").project_id, "")
        self.board.rows_by_label["label-1"] = [r for r in self.board.rows_by_label["label-1"] if r["id"] != "id-1"]
        self.clock.forward(30)
        self.page()
        self.fake.run_behind()
        text = self.page()
        self.assertIn('id="acts-t-ACM-1"', panels(text)["unknown"][1])
        self.assertEqual(links(text)[-2][:2], ("unknown", "Project not known 0 waiting"))

    def test_the_count_is_the_tickets_waiting_in_the_tab_a_pressed_one_keeps_its_section_and_tab_and_is_not_counted(self):
        self.waiting(project(1, "p1"), project(3, "p2"))
        self.page()
        self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.assertEqual(self.registry_store().live_press("id-1", "1").project_id, "p1")      # the press keeps the id, not only the name
        self.board.rows_by_label["label-1"] = [r for r in self.board.rows_by_label["label-1"] if r["id"] != "id-1"]
        self.clock.forward(30)
        self.page()
        self.fake.run_behind()
        text = self.page()
        row = links(text)
        self.assertEqual([(one[0], one[1]) for one in row], [("p-p1", "App 0 waiting"), ("p-p2", "Website 1 waiting"), (PLAN, "Planning 1 waiting")])
        self.assertIn('id="acts-t-ACM-1"', panels(text)["p-p1"][1])
        self.assertIn("pressed", panels(text)["p-p1"][1])

    def test_a_pressed_ticket_of_a_row_made_before_the_project_id_was_kept_is_placed_by_its_name_or_in_the_unknown_tab(self):
        names = {"p1": "App", "p2": "Website", "p3": "Website"}
        mine = lambda words, round_="1": PressRow(1, "id-1", round_, 1.0, "complete", "alice", 2.0, "", "", "done", [], "ACM-1", "T", words, "S")   # noqa: E731
        self.assertEqual(tabs.tab_of_press("", "App", False, names, "pp"), "p-p1")
        self.assertEqual(tabs.tab_of_press("", "Website", False, names, "pp"), "unknown")      # two projects of that name
        self.assertEqual(tabs.tab_of_press("", "project unknown", False, names, "pp"), "unknown")
        self.assertEqual(tabs.tab_of_press("", "whatever", True, names, "pp"), PLAN)
        self.assertEqual(mine("App").project_id, "")


class OpeningTabTest(TabsCase):
    def current(self, path="/"):
        text = self.page(path=path)
        return [one[0] for one in links(text) if one[3]], text

    def test_with_no_tab_asked_the_view_opens_on_the_tab_whose_ticket_has_waited_longest(self):
        self.waiting(project(1, "p1", blockedTransitionAt="2026-12-01T10:00:00Z"), project(3, "p2", blockedTransitionAt="2026-11-01T10:00:00Z"))
        now, text = self.current()
        self.assertEqual(now, ["p-p2"])
        self.assertEqual({i: hidden for i, (hidden, _) in panels(text).items()}, {"p-p1": True, "p-p2": False, PLAN: True})

    def test_a_planning_ticket_that_has_waited_longer_opens_planning(self):
        self.board.rows_by_label["label-4"] = [prow(20, blockedTransitionAt="2026-10-01T10:00:00Z")]
        self.waiting(project(1, "p1", blockedTransitionAt="2026-12-01T10:00:00Z"))
        self.board.rows_by_label["label-4"] = [prow(20, blockedTransitionAt="2026-10-01T10:00:00Z")]
        self.assertEqual(self.current()[0], [PLAN])

    def test_with_nothing_waiting_it_opens_planning(self):
        self.waiting(planning=False)
        self.assertEqual(self.current()[0], [PLAN])

    def test_an_asked_tab_the_page_has_is_opened(self):
        self.waiting(project(1, "p1", updatedAt="2026-11-01T10:00:00Z"), project(3, "p2"))
        self.assertEqual(self.current("/?tab=p-p2")[0], ["p-p2"])
        self.assertEqual(self.current("/?tab=planning")[0], [PLAN])

    def test_a_tab_that_is_not_there_opens_the_default_and_is_never_an_error_whatever_the_string(self):
        self.waiting(project(1, "p1", updatedAt="2026-11-01T10:00:00Z"), project(3, "p2"))
        hostile = ["nope", "", "P-P1", "p1", "x" * 12000, "<script>alert(1)</script>", '"><img src=x onerror=alert(1)>', "%0d%0aSet-Cookie: a=b",
                   "%00", "%ff%fe", "..%2f..%2f", "p-p1%00", "p-p1&frame=1", "planning%20", "‮", "tab=planning", "{{7*7}}"]
        for value in hostile:
            for path in ("/?tab=" + value, "/?tab=" + quote(value, safe=""), "/?tab=p-p2&tab=" + value, "/?tab[]=" + value):
                with self.subTest(path=path[:60]):
                    now, text = self.current(path)
                    self.assertEqual(now, ["p-p2"] if path.startswith("/?tab=p-p2&tab=") else ["p-p1"])      # the default: the longest waiting
                    self.assertNotIn("<script>alert(1)", text)
                    self.assertNotIn("<img src=x", text)
                    self.assertNotIn("Set-Cookie: a=b", text)

    def test_a_tab_value_is_never_echoed_into_the_page(self):
        self.waiting(project(1, "p1"))
        text = self.page(path="/?tab=zzmarker-never-echoed")
        self.assertNotIn("zzmarker-never-echoed", text)


class AddressTest(TabsCase):
    def test_every_tab_link_is_a_plain_link_to_the_view_with_the_tab_in_the_query_and_no_target(self):
        self.waiting(project(1, "p1"), project(3, "p2"))
        text = self.page()
        nav = re.search(r'<nav class="qa-tabs".*?</nav>', text, re.S).group(0)
        self.assertNotIn("target=", nav)
        self.assertEqual([one[2] for one in links(text)], ["/?tab=p-p1", "/?tab=p-p2", "/?tab=planning"])
        self.assertIn('<nav class="qa-tabs" aria-label="Board projects"', nav)
        self.assertEqual(nav.count('aria-current="page"'), 1)

    def test_in_the_frame_the_marker_stays_in_every_tab_link_and_no_link_leaves_the_frame_but_the_release_row(self):
        self.waiting(project(1, "p1"), project(3, "p2"))
        text = self.page(path="/?frame=1&tab=p-p2")
        self.assertEqual([one[2] for one in links(text)], ["/?frame=1&tab=p-p1", "/?frame=1&tab=p-p2", "/?frame=1&tab=planning"])
        nav = re.search(r'<nav class="qa-tabs".*?</nav>', text, re.S).group(0)
        self.assertNotIn("_top", nav)
        self.assertEqual([one[0] for one in links(text) if one[3]], ["p-p2"])

    def test_a_project_name_with_markup_and_an_id_with_markup_are_escaped_everywhere_and_the_id_is_encoded_in_the_address(self):
        name, pid = '<img src=x onerror=alert(1)> "quoted" & \'q\'', 'id"><script>alert(2)</script>&a=b#c\r\nX: y'
        self.board.project_names[pid] = name
        self.waiting(project(1, pid))
        text = self.page()
        self.assertNotIn("<img src=x", text)
        self.assertNotIn("<script>alert(2)", text)
        self.assertIn(str(escape(name)), text)
        row = links(text)[0]
        self.assertEqual(row[0], "p-" + pid)
        self.assertEqual(row[2], "/?tab=" + quote("p-" + pid, safe=""))
        self.assertNotIn(quote(name, safe=""), text)                      # the name is never put in the address
        self.assertNotIn("\r", row[2])
        self.assertEqual(links(self.page(path=row[2]))[0][3], True)        # and the address finds the tab again
        self.assertIn('name="tab" value="%s"' % escape("p-" + pid), self.page(path=row[2]))

    def test_below_the_tabs_on_every_tab_are_what_was_tested_the_flags_and_the_release_row(self):
        self.waiting(project(1, "p1"), project(3, "p2"))
        for path in ("/?tab=p-p1", "/?tab=planning", "/"):
            text = self.page(path=path)
            end = text.rindex('<div class="qa-panel"')
            for heading in ("What was tested", "Still behind a flag"):
                self.assertGreater(text.index(heading), end)
            self.assertLess(text.index('<nav class="qa-tabs"'), text.index("What was tested"))
            self.assertEqual(text.count("What was tested"), 1)

    def test_the_view_is_one_page_with_every_tabs_sections_in_it_so_a_tab_change_needs_no_request(self):
        self.waiting(project(1, "p1"), project(3, "p2"))
        text = self.page(path="/?tab=p-p1")
        for identifier in ("ACM-1", "ACM-3", "ACM-20"):
            self.assertIn('id="acts-t-%s"' % identifier, text)
        self.assertNotIn("<script>", text)
        self.assertEqual(len(re.findall(r"<script\b", text)), 1)            # view.js, from the service's own address


class NoReadTest(TabsCase):
    def behind(self, paths):
        """The board calls made by loading these pages after the list has gone stale, and by the read that is scheduled behind them."""
        self.clock.forward(5 * 60)
        self.board.calls.clear()
        for path in paths:
            self.page(path=path)
        in_request = list(self.board.calls)
        self.fake.run_behind()
        return in_request, list(self.board.calls)

    def test_changing_tab_does_not_read_the_board_again(self):
        self.waiting(project(1, "p1"), project(3, "p2"))
        self.page()                                         # first open reads and keeps the list
        self.fake.run_behind()
        plain_request, plain = self.behind(["/", "/", "/", "/"])
        tabbed_request, tabbed = self.behind(["/", "/?tab=p-p2", "/?tab=planning", "/?frame=1&tab=p-p1"])
        self.assertEqual(plain_request, [])                 # a page is drawn from what is kept
        self.assertEqual(tabbed_request, [])                # and so is a tab change: nothing is read inside the request
        self.assertTrue(plain, "the page after a stale list schedules a read behind it")
        self.assertEqual(tabbed, plain)                     # the read behind four tab loads is the read behind four plain loads
        self.board.calls.clear()
        self.page()
        scheduled = self.fake.run_behind()                  # what a plain reload schedules behind it
        for path in ("/?tab=p-p2", "/?tab=planning", "/?tab=p-p1", "/?tab=nope"):
            self.board.calls.clear()
            self.page(path=path)
            self.assertEqual(self.board.calls, [], path)
            self.assertEqual(self.fake.run_behind(), scheduled, path)      # a followed tab link schedules what a reload does, no more


class StayOnTheTabTest(TabsCase):
    def go(self, path="/note", **fields):
        return self.post(path, **fields)

    def test_a_note_a_press_and_a_notify_without_script_come_back_to_the_tab_they_were_on_even_when_it_is_not_the_default(self):
        self.waiting(project(1, "p1", updatedAt="2026-12-01T12:00:00Z"), project(3, "p2", updatedAt="2026-11-01T10:00:00Z"))
        text = self.page(path="/?tab=p-p1")
        self.assertIn('name="tab" value="p-p1"', section(text, "t-ACM-1"))
        saved = self.save(ticket="id-1", note="hello", tab="p-p1")
        self.assertEqual(saved.header("Location"), "/?tab=p-p1#acts-t-ACM-1")
        notified = self.post("/notify", ticket="id-1", round="1", tab="p-p1")
        self.assertEqual(notified.header("Location"), "/?tab=p-p1#acts-t-ACM-1")
        pressed = self.post("/press", ticket="id-1", kind="complete", tab="p-p1")
        self.assertEqual(pressed.header("Location"), "/?tab=p-p1#acts-t-ACM-1")
        self.assertEqual([one[0] for one in links(self.page(path=pressed.header("Location").split("#")[0])) if one[3]], ["p-p1"])

    def test_the_new_ticket_box_and_a_planning_press_come_back_to_the_planning_tab(self):
        self.waiting(project(1, "p1"))
        self.page()
        new = self.post("/note", ticket="", round="new", note="a thing", do="save", tab=PLAN)
        self.assertEqual(new.header("Location"), "/?tab=planning#acts-new")
        cut = self.post("/press", ticket="id-20", kind="write", tab=PLAN)
        self.assertEqual(cut.header("Location"), "/?tab=planning#acts-t-ACM-20")

    def test_with_the_frame_the_marker_stays_in_the_redirect_after_the_tab(self):
        self.waiting(project(1, "p1"))
        self.page()
        saved = self.save(ticket="id-1", note="x", tab="p-p1", suffix="?frame=1")
        self.assertEqual(saved.header("Location"), "/?frame=1&tab=p-p1#acts-t-ACM-1")

    def test_a_post_with_no_tab_or_a_stale_one_goes_to_the_tab_that_holds_the_section(self):
        self.waiting(project(1, "p1"), project(3, "p2"))
        self.page()
        self.assertEqual(self.save(ticket="id-3", note="x").header("Location"), "/?tab=p-p2#acts-t-ACM-3")
        self.assertEqual(self.save(ticket="id-3", note="y", tab="p-gone").header("Location"), "/?tab=p-p2#acts-t-ACM-3")

    def test_a_hostile_tab_in_a_post_can_only_select_a_tab_the_page_has_and_never_leaves_the_site_or_adds_a_header(self):
        self.waiting(project(1, "p1"))
        self.page()
        for value in ["//evil.example.test/", "https://evil.example.test", "p-p1\r\nSet-Cookie: x=y", "\r\nLocation: https://evil.example.test", "/\\evil",
                      "%0d%0a", "x" * 20000, "p-p1#evil", "p-p1&frame=1", "planning\x00", "<script>"]:
            with self.subTest(value=value[:30]):
                response = self.save(ticket="id-1", note="n", tab=value)
                location = response.header("Location")
                self.assertEqual(response.status, 303)
                self.assertEqual(location, "/?tab=p-p1#acts-t-ACM-1")
                self.assertNotIn("\r", location)
                self.assertNotIn("\n", location)
                self.assertEqual(len(response.all_headers("Location")), 1)
                self.assertEqual([h for h in response.headers if h[0].lower() == "set-cookie"], [])

    def test_a_valid_but_different_posted_tab_does_not_move_the_answer_away_from_the_tab_that_holds_the_section(self):
        self.waiting(project(1, "p1"), project(3, "p2"))
        self.page()
        held = "/?tab=p-p1#acts-t-ACM-1"
        self.assertEqual(self.save(ticket="id-1", note="a", tab=PLAN).header("Location"), held)
        self.assertEqual(self.post("/notify", ticket="id-1", round="1", tab=PLAN).header("Location"), held)
        self.assertEqual(self.post("/press", ticket="id-1", kind="complete", tab="p-p2").header("Location"), held)
        new = self.post("/note", ticket="", round="new", note="n", do="save", tab="p-p1")
        self.assertEqual(new.header("Location"), "/?tab=planning#acts-new")
        plan = self.post("/note", ticket="id-20", round="planning", note="n", do="save", tab="p-p2")
        self.assertEqual(plan.header("Location"), "/?tab=planning#acts-t-ACM-20")

    def test_the_sentence_a_no_script_post_came_back_with_is_shown_in_the_tab_the_redirect_opens(self):
        self.waiting(project(1, "p1"), project(3, "p2"))
        self.page()
        response = self.save(ticket="id-1", note="remember", tab=PLAN)
        text = self.page(path=response.header("Location").split("#")[0])
        hidden, body = panels(text)["p-p1"]
        self.assertFalse(hidden)
        self.assertIn("Note saved", body)

    def test_a_hostile_tab_names_the_planning_tab_only_when_it_says_planning(self):
        self.waiting(project(1, "p1"))
        self.page()
        self.assertEqual(self.save(ticket="id-1", note="n", tab="PLANNING").header("Location"), "/?tab=p-p1#acts-t-ACM-1")

    def test_a_section_that_is_not_on_the_page_is_answered_at_the_top_on_the_tab_it_came_from_or_the_default(self):
        self.waiting(project(1, "p1"))
        self.page()
        gone = self.post("/note", ticket="id-404", round="1", note="", do="save", tab="p-p1")
        self.assertEqual(gone.header("Location"), "/?tab=p-p1#acts-top")
        nothing = self.post("/note", ticket="id-404", round="1", note="", do="save")
        self.assertEqual(nothing.header("Location"), "/#acts-top")

    def test_the_answer_in_place_and_the_section_reread_carry_the_tab_of_the_section(self):
        self.waiting(project(1, "p1"), project(3, "p2"))
        self.page()
        answer = self.post("/note", ticket="id-3", round="1", note="hello", do="save", inplace=True, tab="p-p2")
        self.assertEqual(answer.status, 200)
        self.assertIn('name="tab" value="p-p2"', answer.text)
        reread = self.client.get("/section?key=t-ACM-3", tv.HOST)
        self.assertIn('name="tab" value="p-p2"', reread.text)

    def test_a_refused_post_still_keeps_what_was_typed_and_a_press_in_one_tab_leaves_another_tabs_note_box_alone(self):
        self.waiting(project(1, "p1"), project(3, "p2"))
        self.page()
        bob = self.sign_in("bob")
        refused = self.post("/note", client=bob, ticket="id-1", round="1", note="never lost", do="save", tab="p-p1")
        self.assertEqual(refused.status, 403)
        self.assertEqual(self.drafts("bob"), [])                               # a refusal saves nothing for someone who may not write
        self.save(ticket="id-3", note="a draft in tab two", tab="p-p2")
        text = self.page(path="/?tab=p-p1")
        self.assertIn("a draft in tab two", panels(text)["p-p2"][1])
        self.assertNotIn("a draft in tab two", panels(text)["p-p1"][1])


class AddressRulesTest(TabsCase):
    def test_the_address_is_built_from_an_id_and_cannot_leave_the_site(self):
        for ident in ["//evil.test", "a\r\nb", "x&y=z#", "é", "/"]:
            built = tabs.address(ident, False, "acts-t-1")
            self.assertTrue(built.startswith("/?tab="), built)
            self.assertNotIn("\r", built)
            self.assertNotIn("\n", built)
            self.assertEqual(built.count("#"), 1)
            self.assertEqual(built.count("&"), 0)
        self.assertEqual(tabs.address("", False), "/")
        self.assertEqual(tabs.address("", True), "/?frame=1")

    def test_chosen_only_returns_an_id_it_was_given_or_the_default(self):
        self.assertEqual(tabs.chosen("a", ["a", "b"], "b"), "a")
        self.assertEqual(tabs.chosen("c", ["a", "b"], "b"), "b")
        self.assertEqual(tabs.chosen(None, ["a"], "a"), "a")
        self.assertEqual(tabs.chosen("a" * 10 ** 6, ["a"], "a"), "a")


class PressedTabTest(TabsCase):
    def settle(self, ticket, **kw):
        """Presses the ticket, the board takes its label away, and the page is read again: the pressed ticket has left the lists."""
        self.page()
        self.post("/press", ticket=ticket, kind="complete", inplace=True, **kw)
        self.board.rows_by_label["label-1"] = [r for r in self.board.rows_by_label["label-1"] if r["id"] != ticket]
        self.clock.forward(30)
        self.page()
        self.fake.run_behind()
        return self.page()

    def test_with_nothing_waiting_but_a_pressed_ticket_still_shown_the_view_opens_on_planning_not_on_that_tab(self):
        self.waiting(project(1, "p1", updatedAt="2026-10-01T10:00:00Z"), planning=False)
        text = self.settle("id-1")
        self.assertEqual([(one[0], one[1], one[3]) for one in links(text)], [("p-p1", "App 0 waiting", False), (PLAN, "Planning 0 waiting", True)])

    def test_a_pressed_ticket_never_decides_the_default_tab_even_when_it_has_waited_longer_than_what_waits(self):
        self.waiting(project(1, "p1", updatedAt="2026-09-01T10:00:00Z"), project(3, "p2", updatedAt="2026-12-01T10:00:00Z"), planning=False)
        text = self.settle("id-1")
        self.assertEqual([one[0] for one in links(text) if one[3]], ["p-p2"])

    def test_a_pressed_ticket_is_placed_by_its_projects_id_so_of_two_projects_with_one_name_it_stays_in_its_own(self):
        self.waiting(project(1, "p2", updatedAt="2026-12-01T10:00:00Z"), project(3, "p3", updatedAt="2026-12-01T11:00:00Z"),
                     project(4, "p3", updatedAt="2026-12-01T12:00:00Z"))
        text = self.settle("id-3")
        found = panels(text)
        self.assertIn('id="acts-t-ACM-3"', found["p-p3"][1])
        self.assertNotIn('id="acts-t-ACM-3"', found["p-p2"][1])
        self.assertEqual([(one[0], one[1]) for one in links(text)][:2], [("p-p2", "Website 1 waiting"), ("p-p3", "Website 1 waiting")])
        self.assertNotIn("unknown", [one[0] for one in links(text)])


class FormsKeepTheirTabTest(TabsCase):
    def every_form_carries(self, markup, tab):
        forms = re.findall(r"<form\b.*?</form>", markup, re.S)
        self.assertTrue(forms, "the section has no form")
        for form in forms:
            self.assertIn('name="tab" value="%s"' % tab, form)
        return forms

    def test_the_new_ticket_box_and_the_planning_ticket_forms_carry_the_planning_tab(self):
        self.waiting(project(1, "p1"))
        text = self.page()
        self.every_form_carries(section(text, "new"), PLAN)
        self.every_form_carries(section(text, "t-ACM-20"), PLAN)

    def test_a_draft_and_the_forms_that_change_it_carry_the_tab_of_their_section(self):
        self.waiting(project(1, "p1"), project(3, "p2"))
        self.page()
        self.save(ticket="id-1", note="a draft")
        forms = self.every_form_carries(section(self.page(), "t-ACM-1"), "p-p1")
        self.assertGreaterEqual(len(forms), 2)               # the note box and the draft's own form
        self.every_form_carries(section(self.page(), "t-ACM-3"), "p-p2")

    def test_the_forms_of_notes_carried_from_another_round_carry_the_tab(self):
        self.waiting(project(1, "p1"))
        self.page()
        self.save(ticket="id-1", note="written in the first look")
        self.waiting(fresh(1, L2, projectId="p1"))
        text = self.page()
        self.clock.forward(30)
        self.page()
        self.fake.run_behind()
        markup = section(self.page(), "t-ACM-1")
        self.assertIn("written in the first look", markup)
        self.assertIn("Notify the team (1)", markup)
        self.every_form_carries(markup, "p-p1")

    def test_the_forms_of_notes_that_may_have_been_sent_carry_the_tab(self):
        self.waiting(project(1, "p1"))
        self.page()
        self.save(ticket="id-1", note="maybe sent")
        self.board.answer_lost.add("add_comment")
        self.post("/notify", ticket="id-1", round="1", inplace=True)
        markup = section(self.page(), "t-ACM-1")
        self.assertIn("Send again", markup)
        self.every_form_carries(markup, "p-p1")

    def test_the_forms_of_a_pressed_ticket_still_in_the_list_and_of_one_that_has_left_it_carry_the_tab(self):
        self.waiting(project(1, "p1"))
        self.page()
        self.post("/press", ticket="id-1", kind="complete", inplace=True)
        self.save(ticket="id-1", note="after the press")
        markup = section(self.page(), "t-ACM-1")
        self.assertIn("Notify the team", markup)
        self.every_form_carries(markup, "p-p1")
        self.board.rows_by_label["label-1"] = []
        self.clock.forward(30)
        self.page()
        self.fake.run_behind()
        left = self.page()
        self.assertIn('id="acts-t-ACM-1"', panels(left)["p-p1"][1])
        self.every_form_carries(section(left, "t-ACM-1"), "p-p1")

    def test_the_forms_of_notes_on_tickets_no_list_holds_carry_the_planning_tab(self):
        self.waiting(project(1, "p1"))
        self.page()
        self.post("/note", ticket="id-404", round="1", note="a note on a ticket that is gone", do="save", identifier="ACM-404")
        markup = section(self.page(), "orphans")
        self.assertIn("a note on a ticket that is gone", markup)
        self.every_form_carries(markup, PLAN)
