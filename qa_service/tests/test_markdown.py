"""The Markdown renderer: what it draws, and that nothing else can be produced.

Every test plants text and asserts the exact output. Markup in the text is never markup in the answer.
"""
import random
import re
import time
import unittest
from html.parser import HTMLParser

import helpers  # noqa: F401  (puts qa on the path)
from qa import markdown

A = '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>'
BOARD = "https://board.example.test"


def R(text, **options):
    return str(markdown.render(text, **options))


class FeaturesTest(unittest.TestCase):
    def test_a_paragraph_and_a_blank_line_between_two(self):
        self.assertEqual(R("one\n\ntwo"), "<p>one</p><p>two</p>")

    def test_headings_are_drawn_below_the_sections_own_level(self):
        self.assertEqual(R("# a\n## b\n###### c", level=3), "<h4>a</h4><h5>b</h5><h6>c</h6>")
        self.assertEqual(R("# a", level=2), "<h3>a</h3>")

    def test_a_heading_never_goes_past_h6(self):
        self.assertEqual(R("##### a\n###### b", level=5), "<h6>a</h6><h6>b</h6>")
        self.assertEqual(R("# a", level=6), "<h6>a</h6>")

    def test_a_heading_without_a_space_after_the_hashes_is_a_paragraph_and_closing_hashes_go(self):
        self.assertEqual(R("#nope"), "<p>#nope</p>")
        self.assertEqual(R("## yes ##", level=2), "<h4>yes</h4>")

    def test_bold_italic_strikethrough_and_code(self):
        self.assertEqual(R("**b** *i* _i2_ __b2__ ~~s~~ `c`"),
                         "<p><strong>b</strong> <em>i</em> <em>i2</em> <strong>b2</strong> <del>s</del> <code>c</code></p>")
        self.assertEqual(R("***both***"), "<p><em><strong>both</strong></em></p>")

    def test_the_rule_of_three_for_runs_that_can_open_and_close(self):
        self.assertEqual(R("*foo**bar*"), "<p><em>foo**bar</em></p>")
        self.assertEqual(R("foo***bar***baz"), "<p>foo<em><strong>bar</strong></em>baz</p>")
        self.assertEqual(R("*foo**bar**baz*"), "<p><em>foo<strong>bar</strong>baz</em></p>")

    def test_three_backticks_with_a_backtick_after_them_are_a_code_span_not_a_fence(self):
        self.assertEqual(R("```x``` y"), "<p><code>x</code> y</p>")

    def test_a_lone_underscore_inside_a_word_is_not_emphasis(self):
        self.assertEqual(R("the label fdr_qa_1 and a_b_c"), "<p>the label fdr_qa_1 and a_b_c</p>")
        self.assertEqual(R("2 * 3 * 4"), "<p>2 * 3 * 4</p>")

    def test_code_shows_marks_as_written(self):
        self.assertEqual(R("`**x** <b>`"), "<p><code>**x** &lt;b&gt;</code></p>")
        self.assertEqual(R("`` a`b ``"), "<p><code>a`b</code></p>")

    def test_a_bullet_list_and_a_numbered_list(self):
        self.assertEqual(R("- a\n- b"), "<ul><li>a</li><li>b</li></ul>")
        self.assertEqual(R("* a\n+ b"), "<ul><li>a</li></ul><ul><li>b</li></ul>")
        self.assertEqual(R("1. a\n2. b"), "<ol><li>a</li><li>b</li></ol>")
        self.assertEqual(R("3) a\n4) b"), '<ol start="3"><li>a</li><li>b</li></ol>')

    def test_lists_nest(self):
        self.assertEqual(R("- a\n  - b\n    - c\n- d"),
                         "<ul><li>a<ul><li>b<ul><li>c</li></ul></li></ul></li><li>d</li></ul>")
        self.assertEqual(R("1. a\n   - b\n2. c"), "<ol><li>a<ul><li>b</li></ul></li><li>c</li></ol>")

    def test_a_list_straight_after_a_line_of_text_starts_a_list(self):
        self.assertEqual(R("Try:\n- a\n- b"), "<p>Try:</p><ul><li>a</li><li>b</li></ul>")

    def test_a_list_with_blank_lines_between_its_items_is_loose(self):
        self.assertEqual(R("- a\n\n- b"), "<ul><li><p>a</p></li><li><p>b</p></li></ul>")

    def test_task_list_boxes_are_shown_and_are_not_controls(self):
        out = R("- [ ] todo\n- [x] done\n- [X] also")
        self.assertEqual(out, '<ul><li><span class="qa-task" role="img" aria-label="not done">☐</span> todo</li>'
                              '<li><span class="qa-task" role="img" aria-label="done">☑</span> done</li>'
                              '<li><span class="qa-task" role="img" aria-label="done">☑</span> also</li></ul>')
        self.assertNotIn("<input", out)
        self.assertNotIn("<form", out)

    def test_a_quote_with_a_paragraph_a_list_and_a_quote_inside(self):
        self.assertEqual(R("> a\n> - b\n>\n> > c"),
                         "<blockquote><p>a</p><ul><li>b</li></ul><blockquote><p>c</p></blockquote></blockquote>")

    def test_a_fenced_code_block_is_escaped_and_keeps_its_lines_and_marks(self):
        self.assertEqual(R("```python\nx = '<b>' # **no**\n\n  y\n```\nafter"),
                         "<pre><code>x = &#39;&lt;b&gt;&#39; # **no**\n\n  y</code></pre><p>after</p>")
        self.assertEqual(R("~~~\na\n~~~"), "<pre><code>a</code></pre>")

    def test_an_unclosed_fence_runs_to_the_end(self):
        self.assertEqual(R("```\na\nb"), "<pre><code>a\nb</code></pre>")

    def test_a_table_with_alignment(self):
        self.assertEqual(R("| a | b | c |\n|:--|--:|:-:|\n| 1 | **2** | 3 |\n| 4 | 5 |"),
                         '<div class="qa-table"><table><thead><tr><th class="qa-left">a</th><th class="qa-right">b</th>'
                         '<th class="qa-center">c</th></tr></thead><tbody>'
                         '<tr><td class="qa-left">1</td><td class="qa-right"><strong>2</strong></td><td class="qa-center">3</td></tr>'
                         '<tr><td class="qa-left">4</td><td class="qa-right">5</td><td class="qa-center"></td></tr>'
                         '</tbody></table></div>')

    def test_a_table_cell_may_hold_an_escaped_pipe_and_a_row_without_outer_pipes(self):
        self.assertEqual(R("a | b\n--|--\nx \\| y | z"),
                         '<div class="qa-table"><table><thead><tr><th>a</th><th>b</th></tr></thead><tbody>'
                         '<tr><td>x | y</td><td>z</td></tr></tbody></table></div>')

    def test_a_pipe_line_without_a_delimiter_row_is_a_paragraph(self):
        self.assertEqual(R("a | b\nc | d"), "<p>a | b<br>c | d</p>")

    def test_a_rule(self):
        self.assertEqual(R("a\n\n---\n\n***\n___\n- - -"), "<p>a</p><hr><hr><hr><hr>")

    def test_a_single_newline_is_a_line_break_by_one_constant(self):
        self.assertEqual(R("a\nb"), "<p>a<br>b</p>")
        self.assertIs(markdown.SINGLE_NEWLINE_IS_BREAK, True)
        saved = markdown.SINGLE_NEWLINE_IS_BREAK
        markdown.SINGLE_NEWLINE_IS_BREAK = False
        try:
            self.assertEqual(R("a\nb"), "<p>a b</p>")
        finally:
            markdown.SINGLE_NEWLINE_IS_BREAK = saved

    def test_crlf_and_cr_are_newlines_and_a_tab_is_indent(self):
        self.assertEqual(R("a\r\nb\rc"), "<p>a<br>b<br>c</p>")
        self.assertEqual(R("- a\n\t- b"), "<ul><li>a<ul><li>b</li></ul></li></ul>")

    def test_empty_none_and_not_a_string(self):
        self.assertEqual(R(""), "")
        self.assertEqual(R(None), "")
        self.assertEqual(R("   \n \n"), "")
        self.assertEqual(R(12), "<p>12</p>")

    def test_a_backslash_makes_the_next_mark_a_letter(self):
        self.assertEqual(R("\\*not\\* \\# \\[x\\](https://a.example.test) a\\b"),
                         "<p>*not* # [x](<a href=\"https://a.example.test\" target=\"_blank\" rel=\"noopener noreferrer\">https://a.example.test</a>) a\\b</p>")

    def test_unmatched_marks_stay_as_typed(self):
        self.assertEqual(R("**a *b `c ~~d [e"), "<p>**a *b `c ~~d [e</p>")


class NothingBecomesMarkupTest(unittest.TestCase):
    def test_html_is_shown_as_text(self):
        for hostile, shown in [
            ("<script>alert(1)</script>", "<p>&lt;script&gt;alert(1)&lt;/script&gt;</p>"),
            ("<img src=x onerror=alert(1)>", "<p>&lt;img src=x onerror=alert(1)&gt;</p>"),
            ("<iframe src=https://evil.example.test></iframe>",
             "<p>&lt;iframe src=" + A % ("https://evil.example.test", "https://evil.example.test") + "&gt;&lt;/iframe&gt;</p>"),
            ("<form action=/x><input name=a></form>", "<p>&lt;form action=/x&gt;&lt;input name=a&gt;&lt;/form&gt;</p>"),
            ("<style>*{}</style>", "<p>&lt;style&gt;*{}&lt;/style&gt;</p>"),
            ("<!-- c -->", "<p>&lt;!-- c --&gt;</p>"),
            ("<![CDATA[ x ]]>", "<p>&lt;![CDATA[ x ]]&gt;</p>"),
            ("<a href=javascript:alert(1)>x</a>", "<p>&lt;a href=javascript:alert(1)&gt;x&lt;/a&gt;</p>"),
            ('<b onclick="x">', "<p>&lt;b onclick=&#34;x&#34;&gt;</p>"),
        ]:
            self.assertEqual(R(hostile), shown, hostile)

    def test_a_block_level_html_line_is_shown_as_text_too(self):
        self.assertEqual(R("<div>\n<script>x</script>\n</div>"),
                         "<p>&lt;div&gt;<br>&lt;script&gt;x&lt;/script&gt;<br>&lt;/div&gt;</p>")

    def test_entities_are_shown_as_written(self):
        self.assertEqual(R("&lt;script&gt; &#60;b&#62; &#x3c;i&#x3e; &amp; &bogus; &#0; &#xD800;"),
                         "<p>&amp;lt;script&amp;gt; &amp;#60;b&amp;#62; &amp;#x3c;i&amp;#x3e; &amp;amp; &amp;bogus; &amp;#0; &amp;#xD800;</p>")

    def test_markup_in_every_place_text_is_written_is_escaped(self):
        bad = '"><img src=x onerror=1>'
        self.assertEqual(R("# %s" % bad), "<h4>&#34;&gt;&lt;img src=x onerror=1&gt;</h4>")
        self.assertEqual(R("- %s" % bad), "<ul><li>&#34;&gt;&lt;img src=x onerror=1&gt;</li></ul>")
        self.assertIn("&lt;img", R("> %s" % bad))
        self.assertIn("&lt;img", R("| %s |\n|--|\n| %s |" % (bad, bad)))
        self.assertIn("&lt;img", R("```\n%s\n```" % bad))
        self.assertIn("&lt;img", R("`%s`" % bad))
        self.assertIn("&lt;img", R("[%s](https://a.example.test/)" % bad))
        self.assertIn("&lt;img", R("![%s](https://a.example.test/i.png)" % bad))
        self.assertNotIn("<img", R("**%s** ~~%s~~" % (bad, bad)))

    def test_an_address_cannot_break_out_of_its_attribute(self):
        out = R('[x](https://a.example.test/"onmouseover="alert(1))')
        self.assertEqual(out, '<p>[x](' + A % ("https://a.example.test/", "https://a.example.test/") + "&#34;onmouseover=&#34;alert(1))</p>")
        out = R("https://a.example.test/x'onclick='y")
        self.assertEqual(out, '<p>' + A % ("https://a.example.test/x", "https://a.example.test/x") + "&#39;onclick=&#39;y</p>")

    def test_the_output_holds_only_the_fixed_tags_and_attributes(self):
        corpus = HOSTILE_CORPUS + [
            "# h\n- [x] a\n  1. b\n> q\n| a |\n|-|\n| b |\n```\nc\n```\n---\n[l](/p) ![i](https://a.example.test/i) **b** https://a.example.test/z",
        ]
        rng = random.Random(7)
        pieces = ["<", ">", "&", '"', "'", "`", "*", "_", "~", "[", "]", "(", ")", "!", "#", "-", "|", "\n", "\n\n", " ", "  ", "> ",
                  "- ", "1. ", "```", "https://a.example.test/", "javascript:", "[x](", "<b>", "&lt;", "\\", ":", "/", "\t", "[ ] ", "---|---"]
        for _ in range(300):
            corpus.append("".join(rng.choice(pieces) for _ in range(rng.randint(1, 40))))
        for text in corpus:
            for options in ({}, {"links": False}, {"board": BOARD, "prefix": "ACM"}):
                assert_only_the_fixed_markup(self, R(text, **options), text)


HOSTILE_CORPUS = [
    "<script>alert(1)</script>", "<img src=x onerror=alert(1)>", "[x](javascript:alert(1))", "![x](javascript:alert(1))",
    "<https://a.example.test/><javascript:alert(1)>", "[a]: javascript:alert(1)\n\n[a]", "[x]\n\n[x]: https://a.example.test",
    "[x][y]\n\n[y]: javascript:alert(1)", "`<b>`", "```\n</code></pre><script>\n```", "| <b> |\n|-|\n| <i> |", "&lt;script&gt;",
    '"><svg onload=1>', "[x](https://a.example.test/ onclick=1)", "[<b>](https://a.example.test/)", "<a href=\"x\">",
]


class _Checker(HTMLParser):
    TAGS = {
        "p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "em", "del", "code", "pre", "ul", "ol", "li", "blockquote",
        "table", "thead", "tbody", "tr", "th", "td", "div", "a", "span", "details", "summary",
    }

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.bad = []
        self.open = []

    def handle_starttag(self, tag, attrs):
        if tag not in self.TAGS:
            self.bad.append("tag " + tag)
        for name, value in attrs:
            self._attribute(tag, name, value)
        if tag not in ("br", "hr"):
            self.open.append(tag)

    def _attribute(self, tag, name, value):
        if name == "class" and re.fullmatch(r"qa-(left|center|right|task|table|where|image|plain|bound|more)", value or ""):
            return
        if tag == "a" and name == "href" and re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d+)?(/[^\s\"'<>`\\]*)?", value or ""):
            return
        if tag == "a" and (name, value) in (("target", "_blank"), ("rel", "noopener noreferrer")):
            return
        if tag == "ol" and name == "start" and re.fullmatch(r"\d{1,9}", value or ""):
            return
        if tag == "span" and ((name, value) in (("role", "img"), ("aria-label", "done"), ("aria-label", "not done"))):
            return
        self.bad.append("attribute %s on %s: %r" % (name, tag, value))

    def handle_endtag(self, tag):
        if not self.open or self.open.pop() != tag:
            self.bad.append("unbalanced </%s>" % tag)

    def handle_comment(self, data):
        self.bad.append("comment")

    def handle_decl(self, decl):
        self.bad.append("declaration")

    def handle_pi(self, data):
        self.bad.append("processing instruction")

    def unknown_decl(self, data):
        self.bad.append("unknown declaration")


def assert_only_the_fixed_markup(case, out, text=""):
    checker = _Checker()
    checker.feed(out)
    checker.close()
    case.assertEqual(checker.bad, [], "%r drew %r" % (text, out))
    case.assertEqual(checker.open, [], "%r left tags open in %r" % (text, out))


class ChecksTheCheckerTest(unittest.TestCase):
    """The checker above must itself reject what it is there to reject."""

    def test_it_rejects_a_script_an_event_attribute_and_a_bad_address(self):
        for bad in ("<script></script>", '<p onclick="x"></p>', '<img src="https://a.example.test/i">', '<a href="javascript:x"></a>',
                    '<a href="http://a.example.test/"></a>', '<p style="x"></p>', "<input>", "<!-- x -->", "<p></div>"):
            case = unittest.TestCase()
            with self.assertRaises(AssertionError, msg=bad):
                assert_only_the_fixed_markup(case, bad)


class LinksTest(unittest.TestCase):
    def test_an_https_link_opens_in_a_new_tab_and_does_not_hand_over_the_opener(self):
        self.assertEqual(R("[words](https://a.example.test/x?y=1&z=2#f)"),
                         "<p>" + A % ("https://a.example.test/x?y=1&amp;z=2#f", "words") + "</p>")

    def test_a_root_relative_link_goes_to_the_board(self):
        self.assertEqual(R("[ACM-7](/ACM/issues/ACM-7)", board=BOARD), "<p>" + A % (BOARD + "/ACM/issues/ACM-7", "ACM-7") + "</p>")
        self.assertEqual(R("[x](/p)", board=BOARD + "/"), "<p>" + A % (BOARD + "/p", "x") + "</p>")

    def test_a_root_relative_link_without_a_board_is_text(self):
        self.assertEqual(R("[x](/p)"), "<p>[x](/p)</p>")

    def test_every_other_address_is_text(self):
        for target in (
            "javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,x", "vbscript:x", "http://a.example.test/", "//evil.example.test/a",
            "\\\\evil.example.test", "/\\evil.example.test", "https:\\\\evil.example.test", "https://a.example.test\\@evil.example.test",
            "https://user:pw@a.example.test/", "https://user@a.example.test/", "java\tscript:alert(1)", "java%0ascript:alert(1)",
            "javascript&#58;alert(1)", "javascript&colon;alert(1)", "%6Aavascript:alert(1)", "\x01javascript:alert(1)", "https://a.example.test/\x00",
            "https://a.example.test/\x07x", "mailto:a@example.test", "ftp://a.example.test/", "#frag", "relative/path",
            "https://", "https:///x", "https://a.example.test:99999999/x", "https://[::1]/x", "https://exämple.test/", "file:///etc/passwd",
            "https://a.example.test/‮",
        ):
            out = R("[x](%s)" % target, board=BOARD)
            self.assertNotIn("<a ", out, target)
            self.assertIn("[x]", out, target)

    def test_autolinks_follow_the_same_rule(self):
        self.assertEqual(R("<https://a.example.test/x>"), "<p>" + A % ("https://a.example.test/x", "https://a.example.test/x") + "</p>")
        for bad in ("<javascript:alert(1)>", "<http://a.example.test/>", "<https://user@a.example.test/>",
                    "<mailto:a@example.test>", "<//a.example.test>"):
            self.assertNotIn("<a ", R(bad), bad)

    def test_reference_style_links_are_never_drawn_so_none_can_smuggle_an_address(self):
        for text in ("[x][y]\n\n[y]: javascript:alert(1)", "[y]\n\n[y]: https://a.example.test/", "[x][]\n\n[x]: javascript:x",
                     "[y]: javascript:alert(1)", "![x][y]\n\n[y]: javascript:x", "[x][y]\n\n[y]: https://a.example.test/"):
            self.assertNotIn("<a ", R(text).replace(A % ("https://a.example.test/", "https://a.example.test/"), ""), text)
            self.assertNotIn("<img", R(text))

    def test_a_bare_https_address_becomes_a_link_and_the_sentence_end_stays_out(self):
        self.assertEqual(R("see https://a.example.test/x."), "<p>see " + A % ("https://a.example.test/x", "https://a.example.test/x") + ".</p>")
        self.assertEqual(R("(https://a.example.test/(a_(b)_c))"),
                         "<p>(" + A % ("https://a.example.test/(a_(b)_c)", "https://a.example.test/(a_(b)_c)") + ")</p>")
        self.assertEqual(R("**https://a.example.test/x**"),
                         "<p><strong>" + A % ("https://a.example.test/x", "https://a.example.test/x") + "</strong></p>")
        self.assertEqual(R("https://a.example.test/a_b_/c_d"), "<p>" + A % ("https://a.example.test/a_b_/c_d", "https://a.example.test/a_b_/c_d") + "</p>")

    def test_a_bare_address_that_is_not_https_or_not_clean_is_text(self):
        for bad in ("http://a.example.test/x", "https://user@a.example.test/", "xhttps://a.example.test/", "https://a.example.test\\x"):
            self.assertNotIn("<a ", R(bad), bad)

    def test_a_link_inside_a_link_is_not_made_and_words_that_are_an_address_are_not_linked_again(self):
        out = R("[see https://a.example.test/in](https://a.example.test/out)")
        self.assertEqual(out.count("<a "), 1)
        self.assertIn('href="https://a.example.test/out"', out)

    def test_words_that_are_an_address_for_somewhere_else_show_where_it_goes(self):
        out = R("[https://good.example.test/](https://evil.example.test/x)")
        self.assertEqual(out, "<p>" + A % ("https://evil.example.test/x", "https://good.example.test/") +
                         ' <span class="qa-where">goes to https://evil.example.test/x</span></p>')
        for words in ("good.example.test", "www.good.example.test/x", "HTTPS://good.example.test"):
            self.assertIn("qa-where", R("[%s](https://evil.example.test/x)" % words), words)
        self.assertIn("goes to https://evil.example.test/x", R("[ https://good.example.test ](https://evil.example.test/x)"))

    def test_words_that_are_the_address_or_ordinary_words_show_nothing_more(self):
        for text in ("[https://a.example.test/x](https://a.example.test/x)", "[a.example.test/x](https://a.example.test/x)",
                     "[https://a.example.test/x/](https://a.example.test/x)", "[the ticket](https://a.example.test/x)",
                     "[v1.2](https://a.example.test/x)", "[e.g. this](https://a.example.test/x)", "[ACM-7](https://a.example.test/x)"):
            self.assertNotIn("qa-where", R(text), text)

    def test_a_board_link_whose_words_are_an_address_shows_where_it_goes(self):
        self.assertIn("goes to " + BOARD + "/x", R("[https://good.example.test](/x)", board=BOARD))

    def test_an_image_is_drawn_as_a_link_and_is_never_loaded(self):
        out = R("![a diagram](https://a.example.test/i.png)")
        self.assertEqual(out, '<p><a href="https://a.example.test/i.png" target="_blank" rel="noopener noreferrer" class="qa-image">a diagram</a></p>')
        for bad in ("<img", "src=", "srcset", "url(", "<picture", "<source"):
            self.assertNotIn(bad, out)

    def test_an_image_without_words_is_called_image_and_a_bad_address_is_text(self):
        self.assertIn(">image</a>", R("![](https://a.example.test/i.png)"))
        self.assertEqual(R("![x](javascript:alert(1))"), "<p>![x](javascript:alert(1))</p>")
        self.assertEqual(R("![x](/i.png)"), "<p>![x](/i.png)</p>")

    def test_an_image_inside_a_link_is_not_a_link_inside_a_link(self):
        out = R("[![pic](https://a.example.test/i.png)](https://a.example.test/big)")
        self.assertEqual(out.count("<a "), 1)
        self.assertEqual(out, "<p>" + A % ("https://a.example.test/big", "pic") + "</p>")

    def test_emphasis_in_link_words_stays_inside_them(self):
        self.assertEqual(R("**[a *b*](https://a.example.test/)**"),
                         "<p><strong>" + A % ("https://a.example.test/", "a <em>b</em>") + "</strong></p>")
        self.assertEqual(R("*[a*](https://a.example.test/)"), "<p>*" + A % ("https://a.example.test/", "a*") + "</p>")

    def test_a_link_is_not_made_around_a_link(self):
        out = R("[a [b](https://a.example.test/in)](https://a.example.test/out)")
        self.assertEqual(out, "<p>[a " + A % ("https://a.example.test/in", "b") + "](" + A % ("https://a.example.test/out", "https://a.example.test/out") + ")</p>")

    def test_a_link_title_is_dropped(self):
        self.assertEqual(R('[x](https://a.example.test/ "t")'), "<p>" + A % ("https://a.example.test/", "x") + "</p>")


class LinksOffTest(unittest.TestCase):
    def test_link_words_stay_and_the_address_is_dropped(self):
        self.assertEqual(R("[words](https://a.example.test/x) and [b](/p)", links=False, board=BOARD), "<p>words and b</p>")

    def test_a_bare_address_and_an_autolink_stay_as_text(self):
        self.assertEqual(R("go https://a.example.test/x <https://a.example.test/y>", links=False),
                         "<p>go https://a.example.test/x https://a.example.test/y</p>")

    def test_an_image_is_its_words_and_no_address(self):
        self.assertEqual(R("![a diagram](https://a.example.test/i.png) ![](https://a.example.test/j.png)", links=False),
                         "<p>a diagram image</p>")

    def test_a_ticket_identifier_is_text_when_links_are_off(self):
        self.assertEqual(R("ACM-12", links=False, board=BOARD, prefix="ACM"), "<p>ACM-12</p>")

    def test_everything_else_is_still_drawn_and_nothing_with_an_address_is_left(self):
        out = R("# h\n**b** [x](https://a.example.test/) ![i](https://a.example.test/i)\n- a", links=False)
        self.assertEqual(out, "<h4>h</h4><p><strong>b</strong> x i</p><ul><li>a</li></ul>")
        self.assertNotIn("href", out)
        self.assertNotIn("a.example.test", out)


class TicketIdentifiersTest(unittest.TestCase):
    def test_an_identifier_with_the_projects_prefix_links_to_the_ticket_on_the_board(self):
        self.assertEqual(R("see ACM-12, then ACM-3.", board=BOARD, prefix="ACM"),
                         "<p>see " + A % (BOARD + "/ACM/issues/ACM-12", "ACM-12") + ", then " + A % (BOARD + "/ACM/issues/ACM-3", "ACM-3") + ".</p>")

    def test_the_board_address_may_end_in_api(self):
        self.assertIn('href="%s/ACM/issues/ACM-1"' % BOARD, R("ACM-1", board=BOARD + "/api", prefix="ACM"))

    def test_other_prefixes_mentions_and_partial_matches_stay_text(self):
        for text in ("XYZ-12", "@ACM-12", "ACM-", "ACM-x", "xACM-12", "ACM-12x", "ACM-12-3", "acm-12", "ACM12", "ACM-1234567890"):
            out = R(text, board=BOARD, prefix="ACM")
            if text == "@ACM-12":
                self.assertEqual(out, "<p>@" + A % (BOARD + "/ACM/issues/ACM-12", "ACM-12") + "</p>")
                continue
            self.assertNotIn("<a ", out, text)

    def test_nothing_is_linked_without_a_board_or_a_prefix(self):
        self.assertEqual(R("ACM-12", prefix="ACM"), "<p>ACM-12</p>")
        self.assertEqual(R("ACM-12", board=BOARD), "<p>ACM-12</p>")

    def test_not_inside_code_or_link_words_or_an_address(self):
        self.assertEqual(R("`ACM-12`", board=BOARD, prefix="ACM"), "<p><code>ACM-12</code></p>")
        self.assertEqual(R("```\nACM-12\n```", board=BOARD, prefix="ACM"), "<pre><code>ACM-12</code></pre>")
        self.assertEqual(R("[ACM-12](https://a.example.test/)", board=BOARD, prefix="ACM").count("<a "), 1)
        self.assertEqual(R("https://a.example.test/ACM-12", board=BOARD, prefix="ACM").count("<a "), 1)

    def test_a_prefix_with_regular_expression_characters_is_taken_as_written(self):
        self.assertEqual(R("A.B-1 AxB-1", board=BOARD, prefix="A.B").count("<a "), 1)

    def test_inside_emphasis_headings_lists_and_tables(self):
        for text in ("**ACM-1**", "# ACM-1", "- ACM-1", "| ACM-1 |\n|-|\n| ACM-1 |"):
            self.assertIn('href="%s/ACM/issues/ACM-1"' % BOARD, R(text, board=BOARD, prefix="ACM"), text)


class BoundsTest(unittest.TestCase):
    def timed(self, text, seconds=3.0, **options):
        start = time.monotonic()
        out = R(text, **options)
        took = time.monotonic() - start
        self.assertLess(took, seconds, "%.2fs for %r..." % (took, text[:20]))
        assert_only_the_fixed_markup(self, out, text[:30])
        return out

    def test_the_stated_bounds_are_constants(self):
        self.assertEqual((markdown.MAX_CHARS, markdown.MAX_DEPTH, markdown.MAX_COLUMNS, markdown.MAX_ROWS),
                         (60000, 6, 20, 300))

    def test_a_text_over_the_size_is_drawn_in_part_with_a_sentence(self):
        paragraphs = "\n\n".join("para %d" % n for n in range(20000))
        self.assertGreater(len(paragraphs), markdown.MAX_CHARS)
        out = R(paragraphs)
        self.assertIn("<p>para 0</p>", out)
        self.assertNotIn("para 19999", out)
        self.assertTrue(out.endswith('<p class="qa-bound">' + markdown.SIZE_SENTENCE + "</p>"), out[-200:])
        self.assertIn("60000", markdown.SIZE_SENTENCE)

    def test_a_text_at_the_size_is_drawn_whole_with_no_sentence(self):
        out = R("a" * markdown.MAX_CHARS)
        self.assertNotIn("qa-bound", out)

    def test_one_line_over_the_size_is_cut_not_dropped(self):
        out = R("x" * (markdown.MAX_CHARS + 5))
        self.assertIn("qa-bound", out)
        self.assertEqual(out.split("<p class=\"qa-bound\">")[0].count("x"), markdown.MAX_CHARS)

    def test_nesting_over_the_depth_is_drawn_as_written_with_a_sentence(self):
        deep = "> " * 8 + "deep"
        out = R(deep)
        self.assertEqual(out.count("<blockquote>"), markdown.MAX_DEPTH)
        self.assertIn('<p class="qa-plain">&gt; &gt; deep</p>', out)
        self.assertTrue(out.endswith('<p class="qa-bound">' + markdown.NESTING_SENTENCE + "</p>"))

    def test_nesting_at_the_depth_has_no_sentence(self):
        out = R("> " * markdown.MAX_DEPTH + "ok")
        self.assertEqual(out.count("<blockquote>"), markdown.MAX_DEPTH)
        self.assertNotIn("qa-bound", out)

    def test_lists_nested_over_the_depth_are_cut_the_same_way(self):
        text = "\n".join("  " * n + "- item%d" % n for n in range(10))
        out = R(text)
        self.assertEqual(out.count("<ul>"), markdown.MAX_DEPTH)
        self.assertIn("qa-bound", out)
        self.assertIn("item9", out)

    def test_emphasis_nested_over_the_depth_is_shown_without_the_deeper_marks_and_says_so(self):
        text = "".join("*a " for _ in range(9)) + "x" + "".join(" a*" for _ in range(9))
        out = R(text)
        self.assertEqual(out.count("<em>"), markdown.MAX_DEPTH)
        self.assertIn("qa-bound", out)

    def test_a_table_wider_than_the_width_is_plain_text_with_a_sentence(self):
        wide = "|" + "a|" * 21 + "\n|" + "-|" * 21 + "\n|" + "b|" * 21
        out = R(wide)
        self.assertNotIn("<table", out)
        self.assertIn('<p class="qa-plain">' + wide + "</p>", out)
        self.assertTrue(out.endswith('<p class="qa-bound">' + markdown.TABLE_SENTENCE + "</p>"))
        fits = "|" + "a|" * 20 + "\n|" + "-|" * 20 + "\n|" + "b|" * 20
        self.assertIn("<table", R(fits))
        self.assertNotIn("qa-bound", R(fits))

    def test_a_table_longer_than_the_rows_is_plain_text_too(self):
        many = "| a |\n|-|\n" + "| b |\n" * (markdown.MAX_ROWS + 1)
        out = R(many)
        self.assertNotIn("<table", out)
        self.assertIn("qa-bound", out)

    def test_hostile_text_is_drawn_inside_a_time_bound(self):
        N = 50000
        for name, text in {
            "quotes": ">" * 10000, "spaced quotes": "> " * 5000, "brackets": "[" * 10000, "closers": "]" * 10000,
            "bracket pairs": "[a](" * 10000, "bracket pairs 2": "[a](b)" * 8000, "nested links": "[" * 5000 + "a](https://a.example.test/)" * 5000,
            "stars": "*" * N, "underscores": "_" * N, "ticks": "`" * N, "tildes": "~" * N, "alternating": "*a" * 20000,
            "open stars": "*a " * 15000, "closing stars": "a* " * 15000, "mixed": "*_~" * 15000, "tick pairs": "`a" * 20000,
            "tick runs": "".join("`" * (n % 9 + 1) + " " for n in range(10000)), "lts": "<" * N, "autolink starts": "<https://a" * 5000,
            "images": "![" * 10000, "bangs": "!" * N, "backslashes": "\\" * N, "ampersands": "&" * N, "table row": "|" + "a|" * 20000,
            "table rows": "| a |\n|-|\n" + "| b |\n" * 5000, "table header": "|a" * 10000 + "|\n" + "|-" * 10000 + "|\n",
            "unclosed fences": "```\n" * 10000, "fence per line": "```a\n`" * 10000, "deep lists": "\n".join(" " * n + "- a" for n in range(0, 2000)),
            "deep ordered": "".join("1. " * 5000), "bullets": "- " * 20000, "dashes": "-" * N, "rules": "---\n" * 10000, "hashes": "#" * N,
            "heading lines": "# a\n" * 10000, "lines": "a\n" * 30000, "blank lines": "\n" * N, "spaces": " " * N, "tasks": "- [ ] " * 8000,
            "https": "https://a.example.test/" * 2500, "addresses": "https://a.example.test/x) " * 2000, "close parens": "https://a.example.test/" + ")" * N,
            "idents": "ACM-1 " * 9000, "words": "[a b " * 10000, "emphasis in links": "[*a*](https://a.example.test/)" * 1500,
            "mismatched runs": "_a " * 10000 + "a* " * 10000, "mismatched tildes": "~~a " * 8000 + "a* " * 8000, "closers before openers": "a* " * 10000 + "*a " * 10000,
            "strong runs": "**a** " * 8000, "nested quotes and lists": "> - " * 8000,
        }.items():
            with self.subTest(name):
                self.timed(text, board=BOARD, prefix="ACM")

    def test_the_deepest_hostile_nesting_does_not_hit_the_interpreters_limit(self):
        for text in (">" * 59999, "- " * 29999, "[" * 59999, "*a " * 19999 + "x", "> " * 29999 + "x", "(" * 59999, "[a](b" * 11000):
            self.timed(text)

    def test_the_longer_the_hostile_text_the_time_does_not_grow_faster_than_the_text(self):
        def took(n):
            best = 99.0
            for _ in range(3):
                start = time.monotonic()
                R("*a " * n + "[" * n + "`" * n)
                best = min(best, time.monotonic() - start)
            return best
        small, big = took(2000), took(16000)
        self.assertLess(big, max(small, 0.02) * 8 * 4, "%.3f -> %.3f" % (small, big))


class FallbackTest(unittest.TestCase):
    def test_an_error_in_drawing_shows_the_text_escaped_and_says_so_and_never_raises(self):
        saved = markdown._Draw.blocks

        def broken(self, *args, **kwargs):
            raise RecursionError("deep")
        markdown._Draw.blocks = broken
        try:
            out = R("# <b>x</b>\n\ntext")
        finally:
            markdown._Draw.blocks = saved
        self.assertEqual(out, '<p class="qa-plain"># &lt;b&gt;x&lt;/b&gt;\n\ntext</p><p class="qa-bound">' + markdown.FALLBACK_SENTENCE + "</p>")

    def test_any_exception_class_falls_back(self):
        saved = markdown._Draw.blocks
        for error in (ValueError("x"), KeyError("k"), RecursionError("r"), IndexError("i")):
            def broken(self, *args, **kwargs):
                raise error
            markdown._Draw.blocks = broken
            try:
                self.assertIn("qa-plain", R("a"))
            finally:
                markdown._Draw.blocks = saved


class FoldTest(unittest.TestCase):
    TEXT = "first paragraph\n\n```\ncode\n\nstill code\n```\n\n| a | b |\n|-|-|\n| 1 | 2 |\n\nlast paragraph with **bold**"

    def test_a_text_within_the_limit_has_no_fold(self):
        self.assertNotIn("<details", R("short", fold=100))

    def test_a_long_text_is_cut_at_a_blank_line_and_the_fold_opens_the_whole(self):
        text = "\n\n".join("paragraph number %d" % n for n in range(10))
        out = R(text, fold=60)
        head, rest = out.split('<details class="qa-more"><summary>Show all of it</summary>')
        self.assertIn("paragraph number 0", head)
        self.assertNotIn("paragraph number 9", head)
        for n in range(10):
            self.assertIn("<p>paragraph number %d</p>" % n, rest)
        self.assertTrue(rest.endswith("</details>"))

    def test_the_cut_is_never_inside_a_fence(self):
        head = markdown.cut_before_rendering(self.TEXT, 30)
        self.assertEqual(head, "first paragraph")
        head = markdown.cut_before_rendering(self.TEXT, 25)
        self.assertEqual(head, "first paragraph")
        text = "```\n" + "line\n\n" * 30 + "```\n\nafter"
        self.assertEqual(markdown.cut_before_rendering(text, 40), "```\n" + "line\n\n" * 30 + "```")

    def test_the_cut_is_never_inside_a_table_or_a_link_or_an_emphasis_run(self):
        text = "intro\n\n| a | b |\n|-|-|\n| 1 | 2 |\n| 3 | 4 |\n\n**bold\nacross** and [a\nlink](https://a.example.test/)\n\nend"
        for limit in range(1, len(text)):
            head = markdown.cut_before_rendering(text, limit)
            self.assertIn(head, ("intro", "intro\n\n| a | b |\n|-|-|\n| 1 | 2 |\n| 3 | 4 |",
                                 "intro\n\n| a | b |\n|-|-|\n| 1 | 2 |\n| 3 | 4 |\n\n**bold\nacross** and [a\nlink](https://a.example.test/)", text), limit)

    def test_when_the_only_boundary_is_past_the_limit_the_next_one_is_used(self):
        self.assertEqual(markdown.cut_before_rendering("a" * 100 + "\n\nb", 10), "a" * 100)

    def test_a_text_with_no_boundary_is_not_cut(self):
        self.assertEqual(markdown.cut_before_rendering("a" * 100, 10), "a" * 100)
        self.assertNotIn("<details", R("a" * 100, fold=10))

    def test_a_cut_text_with_marks_has_no_half_mark_when_drawn(self):
        text = "**a very long bold paragraph that goes on and on**\n\n" + "x\n\n" * 20
        head_html = R(text, fold=20).split("<details")[0]
        self.assertEqual(head_html, "<p><strong>a very long bold paragraph that goes on and on</strong></p>")

    def test_the_cut_is_made_before_the_text_is_drawn(self):
        drawn = []
        real = markdown._Draw.whole

        def spy(self, text, *a, **k):
            drawn.append(text)
            return real(self, text, *a, **k)
        markdown._Draw.whole = spy
        try:
            R("one\n\ntwo\n\nthree", fold=5)
        finally:
            markdown._Draw.whole = real
        self.assertEqual(drawn, ["one", "one\n\ntwo\n\nthree"])


class InlineTest(unittest.TestCase):
    def test_inline_draws_marks_but_no_blocks(self):
        self.assertEqual(R("# not a heading **b**\n- x", inline=True), "# not a heading <strong>b</strong> - x")

    def test_inline_links_follow_the_same_rule(self):
        self.assertEqual(R("[x](javascript:1) [y](https://a.example.test/)", inline=True),
                         "[x](javascript:1) " + A % ("https://a.example.test/", "y"))


class SafeMarkupTest(unittest.TestCase):
    def test_the_result_is_markup_and_escaping_it_again_changes_nothing(self):
        out = markdown.render("<b>x</b>")
        from markupsafe import Markup, escape
        self.assertIsInstance(out, Markup)
        self.assertEqual(escape(out), out)

    def test_one_place_marks_text_as_safe_and_no_template_does(self):
        import os
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qa")
        found = {}
        for folder, _, names in os.walk(root):
            for name in names:
                if not name.endswith((".py", ".html", ".js")) or "fakes" in folder:
                    continue
                path = os.path.join(folder, name)
                with open(path, encoding="utf-8") as handle:
                    body = handle.read()
                hits_markup = len(re.findall(r"\|\s*safe\b|\bMarkup\(|\bMarkup\s*\(|mark_safe|autoescape\s+false", body))
                if hits_markup:
                    found[os.path.relpath(path, root)] = hits_markup
        self.assertEqual(found.get("markdown.py"), 1, found)
        self.assertEqual(sorted(found), ["markdown.py"], found)
