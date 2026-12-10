import re

import test_view_page as tv
from qa import waiting
from qa.fresh import LISTS_FLOOR_S

DESC = "Intro for the agent.\n\n**What:** Adds the **footer** and `fixes` the *count*.\nSecond line.\n\n**Why:** hidden"


class SummaryTextTest(tv.helpers.unittest.TestCase):
    def test_markdown_emphasis_is_shown_as_plain_text(self):
        self.assertEqual(waiting.summary_of(DESC), "Adds the footer and fixes the count. Second line.")
        self.assertEqual(waiting.summary_of("**What:** The __bold__ one and fdr_qa_1 kept."), "The bold one and fdr_qa_1 kept.")

    def test_every_emphasis_mark_goes_strikethrough_and_runs_of_three_included(self):
        for written, shown in (("**What:** ~~x~~ kept.", "x kept."), ("**What:** ***both*** kept.", "both kept."), ("**What:** ~~**a**~~ b.", "a b."),
                               ("**What:** a __two__ and fdr_qa_1 and _lone_.", "a two and fdr_qa_1 and _lone_."),
                               ("**What:** ****four**** end.", "four end."), ("**What:** a * b * c and 2*3*4.", "a * b * c and 2*3*4.")):
            self.assertEqual(waiting.summary_of(written), shown, written)

    def test_a_description_with_no_what_paragraph_gives_nothing(self):
        self.assertEqual(waiting.summary_of("Just text. **What** is not the marker."), "")


class HeadTest(tv.PageCase):
    def setUp(self):
        super().setUp()
        self.board.rows_by_label = {"label-1": [tv.row(1, description=DESC)]}
        self.board.comments_by_issue = {"id-1": [tv.comment("## What to try\nTHE LONG COMMENT")]}
        self.text = self.page()

    def again(self):
        self.clock.forward(LISTS_FLOOR_S)          # past the floor under an open's read (W-J8)
        self.page()
        self.fake.run_behind()
        return self.page()

    def article(self):
        return re.search(r"<article.*?</article>", self.text, re.S).group(0)

    def test_the_head_reads_number_then_board_project_then_title_with_the_summary_under_it(self):
        head = self.article()
        order = [head.index(word) for word in ("ACM-1", ">App<", "Ticket 1", "Adds the footer and fixes the count.")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn("**", head)

    def test_no_summary_paragraph_is_drawn_when_the_description_has_none(self):
        self.board.rows_by_label = {"label-1": [tv.row(1, description="no marker here")]}
        self.assertNotIn('class="qa-summary"', self.again())

    def test_a_section_starts_collapsed_with_only_the_long_comment_inside_the_fold(self):
        article = self.article()
        fold = re.search(r"<details(?![^>]*\bopen\b)[^>]*>.*?</details>", article, re.S).group(0)
        self.assertNotRegex(article, r"<details[^>]*\bopen\b")
        self.assertIn("THE LONG COMMENT", fold)
        for outside in ("Save note", "QA complete", "A note on ACM-1", "Adds the footer"):
            self.assertIn(outside, article)
            self.assertNotIn(outside, fold)

    def test_the_second_rounds_review_is_inside_the_same_fold(self):
        self.board.rows_by_label = {"label-1": [], "label-2": [tv.row(2, (tv.L2,), description=DESC)]}
        self.board.comments_by_issue = {"id-2": [tv.comment("## What to try\nTRY"), tv.comment("## Review — ACM-2\nTHE REVIEW")]}
        article = self.again()
        folds = re.search(r"<details class=\"qa-more\">.*</details>\s*(?=<div class=\"qa-acts\" id=\"acts-t-ACM-2)", article, re.S).group(0)
        self.assertIn("THE REVIEW", folds)
        self.assertNotIn("Save note", folds)
        self.assertNotIn("Accept", folds.replace("Final accept", ""))
