"""Text from the board and a person's notes are drawn as Markdown on every surface of the view, through the WSGI app, and a script
planted in each is never markup. Every value is made up."""
import re
import unittest

import helpers  # noqa: F401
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
        for wanted in ("<h5>Plan</h5>", '<ul><li><span class="qa-task" role="img" aria-label="done">', "<strong>bold</strong>",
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

    def test_the_summary_keeps_stripping_its_marks_and_is_drawn_inline_without_blocks(self):
        text = self.page()
        found = re.search(r'<p class="qa-summary">(.*?)</p>', text).group(1)
        self.assertEqual(found, "a short summary with code and &lt;script&gt;alert(&#34;x&#34;)&lt;/script&gt;.")

    def test_a_long_what_to_try_is_cut_before_drawing_and_the_fold_opens_the_whole(self):
        long_text = "## What to try\n" + "\n\n".join("step %d of the plan" % n for n in range(400))
        self.board.comments_by_issue["id-1"] = [tv.comment(long_text)]
        text = self.page()
        head, rest = text.split('<details class="qa-more"><summary>%s</summary>' % markdown.FOLD_SUMMARY, 1)
        self.assertNotIn("step 399 of the plan", head.split('<div class="qa-try">')[1])
        self.assertIn("<p>step 399 of the plan</p>", rest.split("</details>")[0])

    def test_a_note_is_drawn_and_its_script_is_not_markup(self):
        self.save(note="**keep** this\n\n- one\n- two " + SCRIPT)
        text = self.page()
        contains(self, text, '<div class="qa-body"><p><strong>keep</strong> this</p><ul><li>one</li><li>two &lt;script&gt;')
        self.assertNotIn("<script>", text)
        contains(self, text, "**keep** this")           # the box where it is changed still holds the text as typed

    def test_a_ticket_identifier_in_a_note_is_not_linked_but_an_address_is(self):
        self.save(note="see https://a.example.test/x and ACM-9")
        text = self.page()
        contains(self, text, 'rel="noopener noreferrer">https://a.example.test/x</a> and ACM-9</p></div>')


class ActsTemplateTest(unittest.TestCase):
    """The notes in every state of a section, drawn by the template with the notes planted with a script and marks."""
    BODY = "**b** " + SCRIPT + "\n\n- item"
    DRAWN = '<div class="qa-body"><p><strong>b</strong> &lt;script&gt;alert(&#34;x&#34;)&lt;/script&gt;</p><ul><li>item</li></ul></div>'

    def render(self, acts):
        return pages.render("_acts.html", acts=acts, qa={"suffix": ""}, csrf="t", max_note=100)

    def base(self, **extra):
        data = {"key": "k", "place": None, "said": "", "kind": "ticket", "sent": [], "drafts": [], "carried": [], "held": [], "press": None,
                "may_press": False, "ticket_id": "id-1", "round": "1", "identifier": "ACM-1", "url": "", "stay": 0, "keep_flag": False,
                "button": None, "groups": []}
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
        with open(pages.TEMPLATES + "/view.html", encoding="utf-8") as handle:
            view = handle.read()
        for name in ("t.what_to_try", "t.review", "t.strategist_last", "t.summary"):
            self.assertRegex(view, r"\{\{ %s\|markdown\(" % re.escape(name))
        for old in ("comment_links", "|addresses"):
            self.assertNotIn(old, view)
        with open(pages.TEMPLATES + "/_acts.html", encoding="utf-8") as handle:
            acts = handle.read()
        self.assertEqual(len(re.findall(r"\|markdown\(3\)", acts)), 5)
        self.assertEqual(re.findall(r"\|addresses", acts), ["|addresses"])      # the sentence the service wrote about a press: left plain


if __name__ == "__main__":
    unittest.main()
