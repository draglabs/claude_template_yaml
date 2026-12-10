"""Text from the board and a person's notes are drawn as Markdown on every surface of the view, through the WSGI app, and a script
planted in each is never markup. Every value is made up."""
import re
import unittest

import helpers  # noqa: F401
from test_markdown import R
import test_notes_presses as tn
import test_view_page as tv
from qa import markdown, pages

SCRIPT = '<script>alert("x")</script>'
RICH = "## Plan\n\n- [x] done **bold**\n- [ ] todo\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```\n%s\n```\n\n[a ticket](/ACM/issues/ACM-9) ACM-9 [bad](javascript:alert(1)) " + SCRIPT


def contains(case, text, wanted):
    case.assertTrue(wanted in text, "not on the page: %r" % wanted)   # not assertIn: it would print the whole page


class DrawnTest(tn.Case):
    def setUp(self):
        super().setUp()
        self.board.rows_by_label["label-1"] = [tv.row(1, (tv.L1,), description="**What:** a *short* summary with `code` and " + SCRIPT + ".")]
        self.board.rows_by_label["label-2"] = [tv.row(2, (tv.L2,))]
        self.board.comments_by_issue["id-1"] = [tv.comment("## What to try\n" + RICH % "x < y")]
        self.board.comments_by_issue["id-2"] = [tv.comment("## What to try\ntry two"), tv.comment("## Review — ACM-2\n# Findings\n**block** " + SCRIPT)]
        self.board.comments_by_issue["id-20"] = [tn.agent_comment("# Heading\n1. first\n2. second\n> quoted " + SCRIPT, "2026-12-01T10:00:00Z")]

    def test_what_to_try_is_drawn_below_the_tickets_own_heading_with_every_element(self):
        text = self.page()
        body = re.search(r'<div class="qa-try"><h5>What to try</h5><h5>Plan</h5>.*?</p></div>', text, re.S).group(0)
        for wanted in ("<h5>Plan</h5>", '<ul><li class="qa-taskitem"><span class="qa-task" role="img" aria-label="done">', "<strong>bold</strong>",
                       '<div class="qa-table"><table>', "<pre><code>x &lt; y</code></pre>",
                       '<a href="https://board.example.test/ACM/issues/ACM-9" target="_blank" rel="noopener noreferrer">a ticket</a>',
                       '<a href="https://board.example.test/ACM/issues/ACM-9" target="_blank" rel="noopener noreferrer">ACM-9</a>',
                       "[bad](javascript:alert(1))", "&lt;script&gt;"):
            contains(self, body, wanted)
        self.assertNotIn("<script>", text)

    def test_the_review_the_strategists_last_comment_and_the_summary_are_drawn(self):
        text = self.page()
        contains(self, text, '<h4>Findings</h4><p><strong>block</strong> &lt;script&gt;')
        contains(self, text, '<div class="qa-try"><h4>Heading</h4><ol><li>first</li><li>second</li></ol><blockquote><p>quoted &lt;script&gt;')
        self.assertNotIn("<script>", text)

    def test_the_summary_keeps_stripping_its_marks_and_stays_plain(self):
        text = self.page()
        found = re.search(r'<p class="qa-summary">(.*?)</p>', text).group(1)
        self.assertEqual(found, "a short summary with code and &lt;script&gt;alert(&#34;x&#34;)&lt;/script&gt;.")

    def test_a_long_what_to_try_is_shown_whole_with_no_new_fold(self):
        long_text = "## What to try\n" + "\n\n".join("step %d of the plan" % n for n in range(400))
        self.board.comments_by_issue["id-1"] = [tv.comment(long_text)]
        text = self.page()
        self.assertIn("<p>step 399 of the plan</p>", text)
        self.assertNotIn("Show all of it", text)
        self.board.comments_by_issue["id-1"] = [tv.comment("## What to try\nshort")]
        self.assertEqual(text.count("<details"), self.page().count("<details"))       # only the folds the section already had

    def test_the_summary_is_plain_text_with_no_link_in_it(self):
        self.board.rows_by_label["label-1"] = [tv.row(1, (tv.L1,), description="**What:** see **ACM-9** and https://a.example.test/x and [l](/ACM/issues/ACM-9) ~~done~~.")]
        found = re.search(r'<p class="qa-summary">(.*?)</p>', self.page()).group(1)
        self.assertEqual(found, "see ACM-9 and https://a.example.test/x and [l](/ACM/issues/ACM-9) done.")
        self.assertNotIn("<a ", found)

    def test_the_strategists_last_comment_links_the_board_and_identifiers_in_the_planning_section(self):
        self.board.comments_by_issue["id-20"] = [tn.agent_comment("see ACM-9, [t](/ACM/issues/ACM-9) and <b>ACM-10</b>", "2026-12-01T10:00:00Z")]
        text = self.page()
        block = re.search(r'<div class="qa-try"><p>see .*?</p></div>', text).group(0)
        link = '<a href="https://board.example.test/ACM/issues/ACM-%s" target="_blank" rel="noopener noreferrer">%s</a>'
        self.assertEqual(block, '<div class="qa-try"><p>see ' + link % ("9", "ACM-9") + ", " + link % ("9", "t") + " and &lt;b&gt;ACM-10&lt;/b&gt;</p></div>")

    def test_what_to_try_and_the_review_link_identifiers_too(self):
        self.board.comments_by_issue["id-2"] = [tv.comment("## What to try\ndo ACM-5"), tv.comment("## Review \u2014 ACM-2\nsee ACM-6")]
        text = self.page()
        for number in ("5", "6"):
            self.assertIn('/ACM/issues/ACM-%s" target' % number, text)

    def test_a_note_is_drawn_and_its_script_is_not_markup(self):
        self.save(note="**keep** this\n\n- one\n- two " + SCRIPT)
        text = self.page()
        contains(self, text, '<div class="qa-body"><p><strong>keep</strong> this</p><ul><li>one</li><li>two &lt;script&gt;')
        self.assertNotIn("<script>", text)
        contains(self, text, "**keep** this")           # the box where it is changed still holds the text as typed

    def test_a_notes_identifiers_and_board_links_are_links_just_as_in_a_comment(self):
        # Notes were drawn with no board address and no prefix; a note is now drawn exactly as a comment is (the Template Developer's decision).
        self.save(note="see https://a.example.test/x and ACM-9 and [t](/ACM/issues/ACM-9) <b>ACM-1</b>")
        text = self.page()
        link = '<a href="https://board.example.test/ACM/issues/ACM-9" target="_blank" rel="noopener noreferrer">%s</a>'
        contains(self, text, 'rel="noopener noreferrer">https://a.example.test/x</a> and ' + link % "ACM-9" + " and " + link % "t" + " &lt;b&gt;")


class PageWorkIsBoundedTest(tn.Case):
    """A page holding thirty tickets, each with a hostile comment at the size bound, is drawn inside a stated time."""
    SECONDS = 8.0   # 1,000,000 characters at about 0.2 s per 100,000 (about 2.3 s at the very worst), and the rest of the page

    def test_thirty_hostile_tickets_in_one_get(self):
        import time
        hostile = "## What to try\n" + ("https://a]**_[x](" * 7000)[:markdown.MAX_CHARS - 20]
        self.board.rows_by_label = {"label-1": [tv.row(n, (tv.L1,)) for n in range(1, 31)], "label-2": [], "label-4": []}
        self.board.comments_by_issue = {"id-%d" % n: [tv.comment(hostile)] for n in range(1, 31)}
        self.board.issues = {"id-%d" % n: tn.fresh(n, tv.L1) for n in range(1, 31)}
        self.client.get("/", HOST_)           # the first read
        start = time.monotonic()
        response = self.client.get("/", HOST_)
        took = time.monotonic() - start
        self.assertEqual(response.status, 200)
        self.assertLess(took, self.SECONDS, "%.2fs" % took)
        self.assertGreaterEqual(response.text.count(markdown.BUDGET_SENTENCE), 1)      # the budget ran out, and said so
        self.assertLessEqual(response.text.count('<p class="qa-bound">' + markdown.BUDGET_SENTENCE), 30)
        self.assertNotIn("<script>", response.text)


HOST_ = tn.HOST


class ShownTabFirstTest(tn.Case):
    def test_what_the_person_looks_at_is_drawn_when_the_other_tabs_have_used_their_share(self):
        hostile = "## What to try\n" + ("**x** https://a.b/ " * 8000)[:markdown.MAX_CHARS - 20]
        self.board.project_names = {"p1": "App", "p2": "Other"}
        self.board.rows_by_label = {"label-1": [tv.row(n, (tv.L1,), projectId="p1") for n in range(1, 31)] + [tv.row(40, (tv.L1,), projectId="p2")],
                                    "label-2": [], "label-4": []}
        self.board.comments_by_issue = {"id-%d" % n: [tv.comment(hostile)] for n in range(1, 31)}
        self.board.comments_by_issue["id-40"] = [tv.comment("## What to try\n**the one on view**")]
        self.board.issues = {"id-%d" % n: tn.fresh(n, tv.L1) for n in list(range(1, 31)) + [40]}
        self.client.get("/", tn.HOST)
        text = self.client.get("/?tab=p-p2", tn.HOST).text
        self.assertIn("<strong>the one on view</strong>", text)
        self.assertGreaterEqual(text.count(markdown.BUDGET_SENTENCE), 1)       # the other tab ran out and said so
        self.assertLessEqual(text.count("<strong>x</strong>") // 8000 + 1, 11)   # at most the half it may spend

    def test_every_panel_call_says_whether_its_tab_is_the_one_shown(self):
        view = view_templates()
        self.assertEqual(len(re.findall(r"\|markdown\(3, (?:waiting|planning)\.board_base, (?:waiting|planning)\.ticket_prefix, shown=tab\.current\)", view)), 3)


def view_templates():
    """The view's page: view.html and the board part it includes (_board.html, which the page's refresh also draws alone)."""
    found = ""
    for name in ("view.html", "_board.html"):
        with open(pages.TEMPLATES + "/" + name, encoding="utf-8") as handle:
            found += handle.read()
    return found


class StylesTest(unittest.TestCase):
    """The shifted heading levels are told apart, none outranks the section's own heading, and a task item has no bullet."""

    def sheet(self):
        with open(pages.TEMPLATES + "/base.html", encoding="utf-8") as handle:
            return handle.read()

    def rule_of(self, selector):
        found = re.search(r"(?m)^%s \{([^}]*)\}" % re.escape(selector), self.sheet())
        self.assertIsNotNone(found, selector)
        return found.group(1)

    def size(self, selector):
        return float(re.search(r"font-size: ([0-9.]+)rem", self.rule_of(selector)).group(1))

    def test_three_levels_are_distinguishable_and_below_the_sections_heading(self):
        h4, h5, h6 = (self.rule_of(".qa-try h%d, .qa-body h%d" % (n, n)) for n in (4, 5, 6))
        self.assertEqual(len({h4, h5, h6}), 3)
        sizes = [self.size(".qa-try h%d, .qa-body h%d" % (n, n)) for n in (4, 5, 6)]
        self.assertEqual(sizes, sorted(sizes, reverse=True))
        self.assertEqual(len(set(sizes)), 3)
        with open(pages.TEMPLATES + "/view.html", encoding="utf-8") as handle:
            section = float(re.search(r"\.qa h3 \{[^}]*font-size: ([0-9.]+)rem", handle.read()).group(1))
        self.assertLess(max(sizes), section)

    def test_a_task_item_has_no_bullet_and_the_rule_is_in_the_stylesheet_not_inline(self):
        self.assertIn("list-style: none", self.rule_of(".qa-taskitem"))
        self.assertNotIn("style=", R("- [x] a"))


class ActsTemplateTest(unittest.TestCase):
    """The notes in every state of a section, drawn by the template with the notes planted with a script and marks."""
    BODY = "**b** " + SCRIPT + "\n\n- item ACM-4"
    DRAWN = ('<div class="qa-body"><p><strong>b</strong> &lt;script&gt;alert(&#34;x&#34;)&lt;/script&gt;</p><ul><li>item <a href="https://board.example.test/ACM/issues/ACM-4" '
             'target="_blank" rel="noopener noreferrer">ACM-4</a></li></ul></div>')

    def render(self, acts):
        return pages.render("_acts.html", acts=acts, qa={"suffix": "", "board_base": "https://board.example.test", "ticket_prefix": "ACM"}, csrf="t", max_note=100,
                            refresh=False)

    def base(self, **extra):
        data = {"key": "k", "place": None, "said": "", "kind": "ticket", "sent": [], "drafts": [], "carried": [], "held": [], "press": None,
                "may_press": False, "ticket_id": "id-1", "round": "1", "identifier": "ACM-1", "url": "", "stay": 0, "keep_flag": False,
                "button": None, "groups": [], "tab": ""}
        data.update(extra)
        return data

    def test_a_sent_note_a_draft_a_carried_note_and_a_held_note_are_drawn(self):
        out = self.render(self.base(sent=[{"text": self.BODY, "when": "today"}], drafts=[{"id": 1, "body": self.BODY}],
                                    carried=[{"round_words": "First look", "round": "1", "drafts": [{"id": 2, "body": self.BODY}], "held": []}],
                                    held=[{"id": 3, "body": self.BODY}]))
        self.assertEqual(out.count(self.DRAWN), 4)
        self.assertNotIn("<script>", out)

    def test_a_note_on_a_ticket_that_is_no_longer_waiting_is_drawn(self):
        group = {"url": "", "identifier": "ACM-1", "ticket_id": "id-1", "rounds": [
            {"round_words": "First look", "round": "1", "drafts": [{"id": 1, "body": self.BODY}], "held": [{"id": 2, "body": self.BODY}]}]}
        out = self.render(self.base(kind="orphans", groups=[group]))
        self.assertEqual(out.count(self.DRAWN), 2)

    def test_no_note_is_drawn_inside_a_paragraph_that_a_list_or_table_would_end(self):
        for path in ("_acts.html",):
            with open(pages.TEMPLATES + "/" + path, encoding="utf-8") as handle:
                self.assertNotRegex(handle.read(), r'<p class="qa-body">')


class EveryTextSurfaceTest(unittest.TestCase):
    def test_each_place_the_view_shows_text_from_the_board_asks_the_renderer(self):
        view = view_templates()
        for name in ("t.what_to_try", "t.review", "t.strategist_last"):
            self.assertRegex(view, r"\{\{ %s\|markdown\(3, (waiting|planning)\.board_base, (waiting|planning)\.ticket_prefix, shown=tab\.current\)" % re.escape(name))
        self.assertEqual(view.count("{{ t.summary }}"), 3)       # the one-line summary is plain text: no link in a section's header (W-J1: Start's too)
        for old in ("comment_links", "|addresses"):
            self.assertNotIn(old, view)
        with open(pages.TEMPLATES + "/_acts.html", encoding="utf-8") as handle:
            acts = handle.read()
        self.assertEqual(len(re.findall(r"\|markdown\(3, qa\.board_base, qa\.ticket_prefix\)", acts)), 6)      # W-H4 adds the notes that rode in a held press
        self.assertEqual(re.findall(r"\|addresses", acts), ["|addresses"])      # the sentence the service wrote about a press: left plain


if __name__ == "__main__":
    unittest.main()
