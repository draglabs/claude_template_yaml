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
        self.assertEqual(out, '<ul><li class="qa-taskitem"><span class="qa-task" role="img" aria-label="not done">☐</span> todo</li>'
                              '<li class="qa-taskitem"><span class="qa-task" role="img" aria-label="done">☑</span> done</li>'
                              '<li class="qa-taskitem"><span class="qa-task" role="img" aria-label="done">☑</span> also</li></ul>')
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
        "table", "thead", "tbody", "tr", "th", "td", "div", "a", "span",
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
        if name == "class" and re.fullmatch(r"qa-(left|center|right|task|taskitem|table|where|image|plain|bound)", value or ""):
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

    def test_the_module_docstring_lists_only_tags_that_can_be_written(self):
        self.assertNotIn("details", markdown.__doc__)
        self.assertNotIn("summary", markdown.__doc__.split("Attributes:")[0])
        for tag in ("p br hr", "blockquote", "table thead tbody tr th td", "div a span"):
            self.assertIn(tag, markdown.__doc__)

    def test_the_stated_bounds_are_constants(self):
        self.assertEqual((markdown.MAX_CHARS, markdown.MAX_DEPTH, markdown.MAX_COLUMNS, markdown.MAX_ROWS),
                         (100000, 6, 20, 300))

    def test_a_text_over_the_size_is_drawn_in_part_with_a_sentence(self):
        paragraphs = "\n\n".join("para %d" % n for n in range(20000))
        self.assertGreater(len(paragraphs), markdown.MAX_CHARS)
        out = R(paragraphs)
        self.assertIn("<p>para 0</p>", out)
        self.assertNotIn("para 19999", out)
        self.assertIn('<p class="qa-bound">' + markdown.SIZE_SENTENCE + " ", out[-300:])
        self.assertIn("100000", markdown.SIZE_SENTENCE)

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


class InlineTest(unittest.TestCase):
    def test_inline_draws_marks_but_no_blocks(self):
        self.assertEqual(R("# not a heading **b**\n- x", inline=True), "# not a heading <strong>b</strong> - x")

    def test_inline_links_follow_the_same_rule(self):
        self.assertEqual(R("[x](javascript:1) [y](https://a.example.test/)", inline=True),
                         "[x](javascript:1) " + A % ("https://a.example.test/", "y"))


class LinearTimeTest(unittest.TestCase):
    """Time at twice the text is under 2.5 times the time at the text, for the inputs that were quadratic."""
    INPUTS = {
        "https then ]": lambda n: ("https://a]" * n)[:n], "https then *": lambda n: ("https://a*" * n)[:n], "https then ~": lambda n: ("https://a~" * n)[:n],
        "https then [": lambda n: ("https://a[" * n)[:n], "link ends": lambda n: ("](https://a.b/)" * n)[:n], "no spaces": lambda n: ("https://a.b/" * n)[:n],
        "close parens": lambda n: ("https://a.b/x" + ")" * n)[:n], "underscores": lambda n: ("https://a.b/_" * n)[:n], "stars": lambda n: "*a " * (n // 3),
        "mismatched": lambda n: "_a " * (n // 6) + "a* " * (n // 6), "titles": lambda n: ('[a](https://a.b/ "' * n)[:n], "parens": lambda n: ("[a](https://a.b/(" * n)[:n],
        "angle": lambda n: ("[a](<https://a.b/" * n)[:n], "idents": lambda n: ("ACM-1 " * n)[:n],
        "words dots": lambda n: "[" + ("a." * n)[:n] + "](https://evil.test/)", "words hyphens": lambda n: "[a" + "-" * n + "](https://evil.test/)",
        "words invisible": lambda n: "[" + "\u200b\ufe0f" * (n // 2) + "](https://evil.test/)", "words hosts": lambda n: "[" + ("good.example " * n)[:n] + "](https://evil.test/)",
        "image words": lambda n: "![" + ("a.b" * n)[:n] + "](https://evil.test/)", "words digits": lambda n: "[" + ("1.2.3.4 " * n)[:n] + "](https://evil.test/)",
        "ident marks": lambda n: ("~ACM-5 [ACM-5] <ACM-5> " * n)[:n],
    }

    def best(self, make, n, **options):
        text, best = make(n), 99.0
        for _ in range(5):
            start = time.monotonic()
            R(text, board=BOARD, prefix="ACM", **options)
            best = min(best, time.monotonic() - start)
        return best

    def test_time_at_four_times_the_text_is_under_eight_times_the_time(self):
        """Best of five runs, four times the text, a ratio of eight: linear is 4, quadratic is 16, and a busy machine does not tip it."""
        for name, make in self.INPUTS.items():
            for options in ({}, {"links": False}, {"inline": True}):
                with self.subTest(name=name, options=options):
                    small, big = self.best(make, 15000, **options), self.best(make, 60000, **options)
                    self.assertLess(big, max(small, 0.02) * 8, "%s %s: %.3fs at 15k, %.3fs at 60k" % (name, options, small, big))

    def test_each_is_fast_at_the_bound(self):
        for name, make in self.INPUTS.items():
            with self.subTest(name=name):
                self.assertLess(self.best(make, markdown.MAX_CHARS), 1.5, name)


class BoundOnTheOneLinePathTest(unittest.TestCase):
    def test_the_inline_path_draws_in_part_with_the_sentence(self):
        out = R("a" * (markdown.MAX_CHARS + 50), inline=True)
        self.assertEqual(out.split('<span class="qa-bound">')[0].count("a"), markdown.MAX_CHARS)
        self.assertIn(markdown.SIZE_SENTENCE, out)

    def test_a_240000_character_summary_is_quick(self):
        start = time.monotonic()
        R("**What:** " + "https://a]" * 24000, inline=True)
        self.assertLess(time.monotonic() - start, 1.0)

    def test_the_addresses_filter_is_bounded_too(self):
        from qa import text
        start = time.monotonic()
        out = str(text.addresses("https://a]" * 30000))
        self.assertLess(time.monotonic() - start, 1.0)
        self.assertIn(markdown.SIZE_SENTENCE, out)

    def test_the_inline_fallback_and_notes_are_spans_not_paragraphs(self):
        saved = markdown._Draw.inline

        def broken(self, value):
            raise ValueError("x")
        markdown._Draw.inline = broken
        try:
            out = R("a <b>", inline=True)
        finally:
            markdown._Draw.inline = saved
        self.assertEqual(out, '<span class="qa-plain">a &lt;b&gt;</span> <span class="qa-bound">' + markdown.FALLBACK_SENTENCE + "</span>")
        self.assertNotIn("<p", out)


class PageBudgetTest(unittest.TestCase):
    def test_after_the_budget_texts_are_escaped_plain_with_a_sentence(self):
        with markdown.page_budget(1000):
            first = R("**a** " * 100)            # 600 characters
            second = R("**b** " * 100)           # does not fit in what is left
            third = R("**c** <b>")
        self.assertIn("<strong>a</strong>", first)
        self.assertNotIn("qa-bound", first)
        self.assertTrue(second.startswith('<p class="qa-plain">**b** **b**'), second[:60])
        self.assertTrue(second.endswith('<p class="qa-bound">' + markdown.BUDGET_SENTENCE + "</p>"))
        self.assertEqual(third, '<p class="qa-plain">**c** &lt;b&gt;</p><p class="qa-bound">' + markdown.BUDGET_SENTENCE + "</p>")

    def test_a_text_cut_to_its_own_bound_spends_only_what_it_drew(self):
        with markdown.page_budget(markdown.MAX_CHARS + 10):
            R("x" * (markdown.MAX_CHARS * 2))
            self.assertIn("<strong>", R("**a**"))

    def test_the_shown_tab_may_spend_all_that_is_left_and_the_others_stop_at_half(self):
        with markdown.page_budget(1000):
            self.assertNotIn("qa-bound", R("a" * 400, shown=False))        # 600 left
            other = R("**b** " * 50, shown=False)                          # 300: would leave 300, under the half kept for what is shown
            self.assertIn(markdown.BUDGET_SENTENCE, other)
            self.assertNotIn("qa-bound", R("a" * 500))                     # what is shown still fits
            self.assertIn(markdown.BUDGET_SENTENCE, R("a" * 200))          # now nothing is left

    def test_the_budget_belongs_to_the_thread_drawing_the_page(self):
        import threading
        inside, done = threading.Event(), threading.Event()
        seen = {}

        def other_page():
            inside.wait()
            seen["free"] = R("a" * 500)                                      # no page here: no budget
            with markdown.page_budget(2000):
                seen["own"] = R("a" * 500)
            done.set()
        worker = threading.Thread(target=other_page)
        worker.start()
        with markdown.page_budget(100):
            inside.set()
            done.wait(5)
            self.assertNotIn("qa-bound", R("a" * 90))                        # nothing of the other thread's was spent from this one
            self.assertIn(markdown.BUDGET_SENTENCE, R("a" * 90))
        worker.join(5)
        self.assertNotIn("qa-bound", seen["free"])
        self.assertNotIn("qa-bound", seen["own"])

    def test_with_no_page_there_is_no_budget(self):
        for _ in range(3):
            self.assertNotIn(markdown.BUDGET_SENTENCE, R("a" * markdown.MAX_CHARS))

    def test_the_budget_is_a_number_and_each_page_starts_afresh(self):
        self.assertEqual(markdown.PAGE_BUDGET, 1000000)
        from qa import pages
        template = pages.ENVIRONMENT.from_string("{% for i in range(5) %}{{ t|markdown }}{% endfor %}")
        for _ in range(2):
            with markdown.page_budget():
                out = template.render(t="a" * 90000)
            self.assertEqual(out.count(markdown.BUDGET_SENTENCE), 0)         # 450,000 characters are well within it
        template = pages.ENVIRONMENT.from_string("{% for i in range(30) %}{{ t|markdown }}{% endfor %}")
        with markdown.page_budget():
            out = template.render(t="a" * 90000)
        self.assertEqual(out.count(markdown.BUDGET_SENTENCE), 30 - 1000000 // 90000)

    def test_every_page_is_drawn_inside_a_budget(self):
        from qa import pages
        opened = []
        real = markdown.page_budget

        def spy(*args):
            opened.append(args)
            return real(*args)
        markdown.page_budget = spy
        try:
            pages.render("error.html", project="p", heading="h", detail="d")
        finally:
            markdown.page_budget = real
        self.assertEqual(opened, [()])


class GoesToTest(unittest.TestCase):
    EVIL = "https://evil.example/"

    def goes(self, words, target=None, image=False):
        out = R("%s[%s](%s)" % ("!" if image else "", words, target or self.EVIL))
        return "goes to " + (target or self.EVIL) in out

    TARGET = "https://evil.test/"

    def shows(self, words, image=False):
        out = R("%s[%s](%s)" % ("!" if image else "", words, self.TARGET))
        return "goes to " + self.TARGET in out

    INVISIBLE = ("\ufe0f", "\u034f", "\u180b", "\u17b5", "\U000e0100", "\u2800", "\u3164", "\u200d", "\u00ad", "\uffa0", "\u0301")
    PUNCTUATION = ("\u201cgood.example\u201d", "\u00abgood.example\u00bb", "good.example\u2026", "good.example\u2014", "\u2192good.example", "good.example\u3002",
                   "good\u3002example", "good\uff0eexample", "\uff47ood.example", "good.example=", "#good.example", "$good.example", "good.example+",
                   "good.example&x", "good.example\\\\login", "good.example%2f", "-good.example-", "good.example|", "good.example^", "{good.example}",
                   "good.example~", "good.example`", "_good.example_", "good.example!!", "good.example\u00a0", "good.example\u3000")
    HOSTS = ("192.168.1.1", "192.168.1.1:8443/login", "10.0.0.1/admin", "good.xn--p1ai", "localhost:3000", "LOCALHOST", "x.good.example", "good.example.evil.test",
             "https://good.example\\\\@evil.test/", "good.example\\\\@evil.test", "http://127.0.0.1:80/", "[https://good.example](x)")

    def test_every_disguise_of_a_host_is_still_one_as_link_words_and_as_image_words(self):
        words = [one for one in self.PUNCTUATION + self.HOSTS if "[" not in one]
        words += ["good.example" + one for one in self.INVISIBLE] + [one + "good.example" for one in self.INVISIBLE]
        words += ["good" + one + ".example" for one in self.INVISIBLE] + ["good." + one + "example" for one in self.INVISIBLE]
        self.assertGreaterEqual(len(words), 40)
        for one in words:
            self.assertTrue(self.shows(one), repr(one))
            self.assertTrue(self.shows(one, image=True), "image " + repr(one))

    def test_forty_disguises_built_from_the_character_classes_each_show_where_it_goes(self):
        import itertools
        classes = [self.INVISIBLE[:4], ("\u201c", "\u00ab", "\u2192", "=", "#", "$"), ("\u2026", "\u2014", "+", "&x", "%2f", "\u3002")]
        built = []
        for hidden, before, after in itertools.product(*classes):
            built.append(before + "good" + hidden + ".example" + after)
        self.assertGreaterEqual(len(built), 40)
        for one in built:
            self.assertTrue(self.shows(one), repr(one))

    def test_a_backslash_ends_the_authority_so_the_host_is_the_one_before_it(self):
        self.assertEqual(markdown._hosts_in("https://good.example\\@evil.test/"), ["good.example", "evil.test"])
        self.assertTrue(markdown.goes_somewhere_else("https://good.example\\@evil.test/", self.TARGET))
        self.assertTrue(self.shows("https://good.example\\\\@evil.test/"))        # in Markdown a doubled backslash is the one the reader sees

    def test_the_hosts_found_in_words_are_those_of_runs_whatever_adjoins_them(self):
        self.assertEqual(markdown._hosts_in("see (good.example/login), 10.0.0.1:80 and localhost, v1.2, README.md"), ["good.example", "10.0.0.1", "localhost", "readme.md"])

    def test_the_hosts_compare_whole_a_suffix_or_a_subdomain_is_another_host(self):
        for words in ("evilgood.example", "good.example.evil.test", "x.good.example", "good.example.com"):
            self.assertTrue(markdown.goes_somewhere_else(words, "https://good.example/"), words)
        for words in ("good.example", "www.good.example", "GOOD.example.", "https://good.example:8443/x", "good.example/a?b#c"):
            self.assertFalse(markdown.goes_somewhere_else(words, "https://good.example/"), words)
        self.assertTrue(markdown.goes_somewhere_else("good.example", "https://www.good.example.evil.test/"))
        self.assertTrue(markdown.goes_somewhere_else("good.example", "https://evilgood.example/"))        # the words' host a suffix of the target's
        self.assertTrue(markdown.goes_somewhere_else("good.example", "https://x.good.example/"))

    def test_code_inside_link_words_counts_as_words(self):
        self.assertTrue(self.shows("`good.example`"))
        self.assertTrue(self.shows("a `good.example` b"))

    def test_words_that_are_the_targets_own_host_in_any_disguise_show_nothing(self):
        for words in ("evil.test", "\u201cevil.test\u201d", "evil.test\ufe0f", "https://evil.test/x", "EVIL.test."):
            self.assertFalse(self.shows(words), repr(words))

    def test_links_off_with_no_words_shows_the_word_link_and_nothing_of_the_address(self):
        self.assertEqual(R("[](https://x.example/)", links=False), "<p>link</p>")
        self.assertEqual(R("[\u200b](https://x.example/)", links=False), "<p>link</p>")
        self.assertEqual(R("![](https://x.example/)", links=False), "<p>image</p>")

    def test_an_image_whose_words_are_an_address_shows_where_it_goes(self):
        self.assertTrue(self.goes("https://good.example/login", image=True))

    def test_a_host_with_a_port_query_fragment_userinfo_punctuation_or_invisible_characters_is_an_address(self):
        for words in ("good.example:443", "good.example?next=1", "good.example#x", "good.example.", "good.example,", "(good.example)",
                      "user@good.example", "good.example\u200b", "good\u200b.example", "good.example\u202e", "https://good.example/ - sign in",
                      "go to good.example now", "<good.example>", "GOOD.EXAMPLE", "good.example/login", "https://good.example", "ftp://good.example",
                      "good.example\u2060", "good.ex\u00adample", "www.good.example"):
            self.assertTrue(self.goes(words), words)
            self.assertTrue(self.goes(words, image=True), "image " + words)

    def test_words_that_are_the_targets_own_host_show_nothing_more(self):
        for words in ("evil.example", "https://evil.example/x", "www.evil.example", "evil.example:443", "EVIL.example."):
            self.assertFalse(self.goes(words), words)

    def test_ordinary_words_show_nothing_more(self):
        for words in ("the ticket", "v1.2", "e.g. this", "ACM-7", "Sign in", "1.5", "see 3.4.5 notes", "a.b"):
            self.assertFalse(self.goes(words), words)

    def test_invisible_characters_in_link_words_are_not_drawn(self):
        out = R("[good\u200b.example\u202e](https://evil.example/)")
        self.assertNotIn("\u200b", out)
        self.assertNotIn("\u202e", out)
        self.assertIn(">good.example</a>", out)

    def test_every_invisible_character_is_left_out_of_what_is_drawn_in_link_words_and_alt_words(self):
        for one in self.INVISIBLE[:-1] + ("\u200b", "\u202e", "\u2060", "\ufeff", "\U000e0001", "\x01"):
            for shell in ("[a%sb](https://evil.test/)", "![a%sb](https://evil.test/)", "[`a%sb`](https://evil.test/)"):
                out = R(shell % one)
                self.assertNotIn(one, out, (shell, one))
                self.assertIn("ab", out)

    def test_the_address_in_goes_to_is_escaped(self):
        out = R("[good.example](https://evil.example/?a=1&b=2)")
        self.assertIn('<span class="qa-where">goes to https://evil.example/?a=1&amp;b=2</span>', out)

    def test_an_empty_link_is_drawn_as_its_address(self):
        self.assertEqual(R("[](https://x.example/)"), "<p>" + A % ("https://x.example/", "https://x.example/") + "</p>")
        self.assertEqual(R("[ ](https://x.example/)"), "<p>" + A % ("https://x.example/", "https://x.example/") + "</p>")


class EscapeAroundIdentifiersTest(unittest.TestCase):
    OPTIONS = {"board": BOARD, "prefix": "ACM"}

    def test_markup_before_between_and_after_identifiers_is_escaped_everywhere_they_are_written(self):
        planted = '<b onclick="x">ACM-1</b> & <i>ACM-2</i> "q" \'r\' <script>ACM-3</script>'
        shells = ["%s", "# %s", "- %s", "> %s", "**%s**", "| %s |\n|-|\n| %s |", "1. %s", "- [ ] %s", "[%s](https://a.example.test/)", "![%s](https://a.example.test/i)"]
        for shell in shells:
            text = shell.replace("%s", planted)
            out = R(text, **self.OPTIONS)
            assert_only_the_fixed_markup(self, out, text)
            self.assertNotIn("<script", out, shell)
            self.assertNotIn("<b ", out, shell)
            self.assertNotIn("<i>", out, shell)
            self.assertIn("&lt;", out, shell)
            self.assertIn("&amp;", out, shell)
            self.assertIn("&#34;q&#34;", out.replace("&#34;", "&#34;"), shell)

    def test_exact_output_for_text_around_identifiers(self):
        out = R('<b>x</b> ACM-1 & "y" ACM-2 <i>', **self.OPTIONS)
        self.assertEqual(out, "<p>&lt;b&gt;x&lt;/b&gt; " + A % (BOARD + "/ACM/issues/ACM-1", "ACM-1") + " &amp; &#34;y&#34; " +
                         A % (BOARD + "/ACM/issues/ACM-2", "ACM-2") + " &lt;i&gt;</p>")


class SmallCasesTest(unittest.TestCase):
    def test_a_nul_becomes_the_replacement_character(self):
        self.assertEqual(R("a\x00b"), "<p>a\ufffdb</p>")

    def test_a_list_number_has_at_most_nine_digits(self):
        self.assertEqual(R("123456789. a"), '<ol start="123456789"><li>a</li></ol>')
        self.assertEqual(R("1234567890. a"), "<p>1234567890. a</p>")

    def test_a_negative_or_huge_level_is_clamped(self):
        self.assertEqual(R("# a", level=-8), "<h2>a</h2>")
        self.assertEqual(R("# a", level=0), "<h2>a</h2>")
        self.assertEqual(R("# a", level=99), "<h6>a</h6>")
        self.assertEqual(R("# a", level="x"), "<h4>a</h4>")
        self.assertEqual(R("# a", level=True), "<h4>a</h4>")

    def test_the_nesting_sentence_is_true_for_blocks_and_for_emphasis(self):
        self.assertIn("without its formatting", markdown.NESTING_SENTENCE)
        self.assertNotIn("as it was written", markdown.NESTING_SENTENCE)

    def test_a_single_quoted_title_angle_brackets_and_balanced_parentheses_in_an_address(self):
        u = "https://x.example/y"
        self.assertEqual(R("[a](%s 'title')" % u), "<p>" + A % (u, "a") + "</p>")
        self.assertEqual(R("[a](<%s>)" % u), "<p>" + A % (u, "a") + "</p>")
        self.assertEqual(R("[a](%s(z))" % u), "<p>" + A % (u + "(z)", "a") + "</p>")
        self.assertEqual(R("[a](%s(z)(w) \"t\")" % u), "<p>" + A % (u + "(z)(w)", "a") + "</p>")
        for bad in ("[a](%s(z)" % u, "[a](<%s)" % u, "[a](%s 'unclosed)" % u, "[a](<javascript:alert(1)>)", "[a](<%s >)" % u):
            self.assertNotIn(">a</a>", R(bad), bad)


class IdentifierProseTest(unittest.TestCase):
    def linked(self, text):
        return R(text, board=BOARD, prefix="ACM").count('/issues/')

    def test_an_identifier_inside_an_address_or_an_address_shaped_run_is_not_linked(self):
        for text in ("http://evil.example/ACM-5", "[x](javascript:ACM-7)", "www.evil.example/ACM-2", "mailto:ACM-5@x", "a@b.example/ACM-1",
                     "evil.example/ACM-3", "see https://evil.example/path/ACM-4 now", "x:ACM-1", "ACM-1/ACM-2", "foo.ACM-1"):
            self.assertEqual(self.linked(text), 0, text)

    def test_an_identifier_a_mark_separates_from_an_address_is_not_linked(self):
        for text in ("http://evil.example/~ACM-5", "http://evil.example/!ACM-5", "http://evil.example/[ACM-5]", "http://evil.example/\\_ACM-5",
                     "<ACM-5>", "x<ACM-5>", "/[ACM-5]", "a=ACM-5", "ACM-5=", "http://evil.example/(ACM-5)", "ACM-5)", "(ACM-5", "ACM-5.x",
                     "`x`ACM-5", "ACM-5`x`", "~ACM-5", "ACM-5~", "ACM-5!x", "\\ACM-5"):
            self.assertEqual(self.linked(text), 0, text)

    def test_an_identifier_stands_alone_between_spaces_ends_of_text_or_sentence_punctuation(self):
        for text in ("ACM-1", " ACM-1 ", "see ACM-1", "ACM-1 is", "ACM-1.", "ACM-1,", "ACM-1: yes", "ACM-1; ok", "ACM-1?", "ACM-1!", "ACM-1.\nnext",
                     "(ACM-1)", "(ACM-1).", "a (ACM-1) b", "**ACM-1**", "_ACM-1_ x", "x\nACM-1", "ACM-1\nx", "- ACM-1", "# ACM-1", "| ACM-1 |\n|-|\n| x |"):
            self.assertEqual(self.linked(text), 1, text)

    def test_an_identifier_standing_as_a_word_is_linked(self):
        for text in ("ACM-1", "(ACM-1)", "ACM-1.", "ACM-1,", "see ACM-1: yes", "ACM-1;"):
            self.assertEqual(self.linked(text), 1, text)

    def test_the_link_is_made_by_the_boards_own_builder(self):
        from qa import board
        calls = []
        real = board.issue_url

        def spy(*args):
            calls.append(args)
            return real(*args)
        from qa import ticket_links          # W-J7: the one rule of where an identifier leads builds it
        ticket_links.issue_url = spy
        try:
            out = R("ACM-1", board=BOARD, prefix="ACM")
        finally:
            ticket_links.issue_url = real
        self.assertEqual(calls, [(BOARD, "ACM", "ACM-1")])
        self.assertIn(BOARD + "/ACM/issues/ACM-1", out)


class BlockBehaviourTest(unittest.TestCase):
    def test_a_table_straight_after_a_line_of_text_is_a_table(self):
        out = R("Findings:\n| a | b |\n|---|---|\n| 1 | 2 |")
        self.assertEqual(out, "<p>Findings:</p>" + R("| a | b |\n|---|---|\n| 1 | 2 |"))
        self.assertIn("<table>", out)

    def test_a_pipe_line_followed_by_a_non_delimiter_stays_in_the_paragraph(self):
        self.assertEqual(R("Intro\na | b\nc | d"), "<p>Intro<br>a | b<br>c | d</p>")

    def test_an_empty_item_does_not_make_a_list_loose(self):
        self.assertEqual(R("- a\n- [ ]\n- b"), '<ul><li>a</li><li class="qa-taskitem"><span class="qa-task" role="img" aria-label="not done">\u2610</span></li><li>b</li></ul>')
        self.assertEqual(R("1. a\n2. \n3. c"), "<ol><li>a</li><li></li><li>c</li></ol>")
        self.assertEqual(R("- a\n-\n- c"), "<ul><li>a</li><li></li><li>c</li></ul>")

    def test_a_blank_line_between_items_still_makes_it_loose(self):
        self.assertEqual(R("- a\n\n- \n- c"), "<ul><li><p>a</p></li><li></li><li><p>c</p></li></ul>")

    def test_a_lazy_line_stays_in_the_quote(self):
        self.assertEqual(R("> a\nb"), "<blockquote><p>a<br>b</p></blockquote>")
        self.assertEqual(R("> a\nb\n\nc"), "<blockquote><p>a<br>b</p></blockquote><p>c</p>")
        self.assertEqual(R("> a\n# h"), "<blockquote><p>a</p></blockquote><h4>h</h4>")
        self.assertEqual(R("> a\n- b"), "<blockquote><p>a</p></blockquote><ul><li>b</li></ul>")
        self.assertEqual(R("> ```\n> x\ny"), "<blockquote><pre><code>x</code></pre></blockquote><p>y</p>")

    def test_a_table_start_ends_the_quote_it_follows(self):
        table = R("| a |\n|-|\n| 1 |")
        self.assertEqual(R("> quote\n| a |\n|-|\n| 1 |"), "<blockquote><p>quote</p></blockquote>" + table)
        self.assertEqual(R("> quote\nlazy\n| a |\n|-|\n| 1 |"), "<blockquote><p>quote<br>lazy</p></blockquote>" + table)

    def test_a_task_item_carries_a_class_so_it_can_lose_its_bullet(self):
        out = R("- [x] a\n- b")
        self.assertEqual(out, '<ul><li class="qa-taskitem"><span class="qa-task" role="img" aria-label="done">\u2611</span> a</li><li>b</li></ul>')


class CutTest(unittest.TestCase):
    def test_a_cut_is_never_inside_a_fence_even_in_a_list_item_or_a_quote(self):
        text = "- ```\n  code line one\n\n  code line two\n  ```\n\nafter"
        self.assertEqual(markdown._cut(text, 22), "- ```\n  code line one\n\n  code line two\n  ```")
        quoted = "> ```\n> one\n>\n> two\n> ```\n\nafter"
        self.assertEqual(markdown._cut(quoted, 12), "> ```\n> one\n>\n> two\n> ```")
        plain = "para\n\n```\none\n\ntwo\n```\n\nafter"
        self.assertEqual(markdown._cut(plain, 8), "para")

    def test_a_fence_in_a_quote_or_a_list_item_is_a_fence_when_there_is_no_boundary_to_cut_at(self):
        for text in ("> ```\n> aaa\n> bbb\n> ```", "- ```\n  aaa\n  bbb\n  ```", "1. ```\n   aaa\n   bbb\n   ```", "> - ```\n>   aaa\n>   bbb\n>   ```"):
            self.assertEqual(len(markdown._cut(text, 8)), 8, text)          # no line end outside the fence: cut at the limit, not at the opening line

    def test_a_cut_is_at_the_last_block_boundary_within_the_limit(self):
        self.assertEqual(markdown._cut("one\n\ntwo\n\nthree", 9), "one\n\ntwo")
        self.assertEqual(markdown._cut("short", 100), "short")

    def test_with_no_boundary_the_cut_is_at_a_line_and_then_at_the_limit(self):
        self.assertEqual(markdown._cut("aaa\nbbb\nccc", 9), "aaa\nbbb")
        self.assertEqual(markdown._cut("a" * 50, 9), "a" * 9)

    def test_a_fence_longer_than_the_window_is_cut_at_the_limit(self):
        text = "```\n" + "x\n" * 5000 + "```"
        self.assertEqual(len(markdown._cut(text, 100)), 100)

    def test_a_huge_text_is_looked_at_only_in_part(self):
        start = time.monotonic()
        out = R("a\n" * 2000000)
        self.assertLess(time.monotonic() - start, 1.5)
        self.assertIn(markdown.SIZE_SENTENCE, out)

    def test_the_last_boundary_within_the_limit_is_used_and_a_small_one_is_not_enough(self):
        text = "Intro\n\n" + "".join("- item %d\n" % n for n in range(20000))
        self.assertGreater(len(text), markdown.MAX_CHARS + 2000)
        cut = markdown._cut(text, markdown.MAX_CHARS)
        self.assertGreater(len(cut), markdown.MAX_CHARS // 2)
        self.assertLessEqual(len(cut), markdown.MAX_CHARS)
        self.assertTrue(cut.endswith(tuple("0123456789")))       # at a line end: no half item
        long_line = "## What to try\n" + "word " * 100000
        cut = markdown._cut(long_line, markdown.MAX_CHARS)
        self.assertGreater(len(cut), markdown.MAX_CHARS // 2)
        self.assertTrue(cut.rstrip().endswith("word"))            # a whole word at the end, never half of one

    def test_a_hard_cut_in_the_middle_of_a_word_is_backed_off_to_the_space_before_it(self):
        self.assertEqual(markdown._cut("aa bb cc dd ee ff gg", 10), "aa bb cc")
        self.assertEqual(markdown._cut("aa bb cc dd ee ff gg", 11), "aa bb cc dd")        # at a space: nothing to back off

    def test_a_cut_of_a_long_line_never_ends_inside_a_word_that_could_be_half_a_mark(self):
        cut = markdown._cut("x\n" + "ab" * 100000, 1000)
        self.assertEqual(len(cut), 1000)

    def test_the_sentence_says_how_much_is_not_shown(self):
        out = R("Intro\n\n" + "".join("- item %d\n" % n for n in range(40000)))
        self.assertRegex(out, r"About \d+ characters are not shown")
        self.assertGreater(out.count("<li>"), 5000)
        shown = int(re.search(r"About (\d+) characters are not shown", out).group(1))
        self.assertGreater(shown, 100000)

    def test_the_size_bound_uses_it(self):
        text = "\n\n".join("para %d" % n for n in range(30000))
        out = R(text)
        self.assertIn(markdown.SIZE_SENTENCE, out)
        self.assertTrue(out.split('<p class="qa-bound">')[0].endswith("</p>"))


class SafeMarkupTest(unittest.TestCase):
    def test_the_result_is_markup_and_escaping_it_again_changes_nothing(self):
        out = markdown.render("<b>x</b>")
        from markupsafe import Markup, escape
        self.assertIsInstance(out, Markup)
        self.assertEqual(escape(out), out)

    def test_one_place_marks_text_as_safe_and_nothing_else_can(self):
        import os
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qa")
        found = {}
        for folder, _, names in os.walk(root):
            for name in names:
                path = os.path.join(folder, name)
                rel = os.path.relpath(path, root)
                if not name.endswith((".py", ".html", ".js")):
                    continue
                with open(path, encoding="utf-8") as handle:
                    body = handle.read()
                if name.endswith((".html", ".js")):
                    self.assertIsNone(re.search(r"\|\s*safe\b|autoescape|Markup|mark_safe", body), rel)
                elif name.endswith(".py"):
                    points = markup_points(body)
                    if points:
                        found[rel] = points
        self.assertEqual(list(found), ["markdown.py"], found)
        self.assertEqual([name for _, name in found["markdown.py"]], ["markupsafe", "markupsafe.Markup", "markupsafe.escape", "Markup"])
        import ast
        tree = ast.parse(open(os.path.join(root, "markdown.py"), encoding="utf-8").read())
        render = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "render")
        self.assertEqual([n.id for n in ast.walk(render) if isinstance(n, ast.Name) and n.id == "Markup"], ["Markup"])


def markup_points(source):
    """What this check does and does not catch: it parses each module and finds every import of markupsafe or Markup (aliased or not), every
    name or attribute Markup, mark_safe, SafeString and `__html__`, so a second call, an alias or a re-import cannot hide from a text search.
    It does not catch deliberate obfuscation by someone editing the code (`__import__("markupsafe")`, `type(escape(""))(x)`, getattr
    tricks): that is out of scope for a test and is what review is for.
    Every place a module brings in, names or makes marked-safe text: imports of markupsafe or Markup (aliased or not), any name or
    attribute Markup, mark_safe, SafeString, a `__html__`."""
    import ast
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            if (node.module or "").startswith("markupsafe"):
                found.append((node.lineno, "markupsafe"))
            for one in node.names:
                if (node.module or "").startswith("markupsafe") or one.name in ("Markup", "mark_safe", "SafeString"):
                    found.append((node.lineno, "%s.%s" % (node.module, one.name) if (node.module or "").startswith("markupsafe") else one.name))
        elif isinstance(node, ast.Import):
            found += [(node.lineno, one.name) for one in node.names if one.name.startswith("markupsafe")]
        elif isinstance(node, ast.Name) and node.id in ("Markup", "mark_safe", "SafeString", "__html__"):
            found.append((node.lineno, node.id))
        elif isinstance(node, ast.Attribute) and node.attr in ("Markup", "mark_safe", "SafeString", "__html__"):
            found.append((node.lineno, node.attr))
        elif isinstance(node, ast.FunctionDef) and node.name == "__html__":
            found.append((node.lineno, "__html__"))
    return sorted(found)


class MarkupPointsTest(unittest.TestCase):
    def test_the_structural_check_sees_an_alias_a_module_attribute_and_a_second_call(self):
        for code in ("from markupsafe import Markup as _M\n_M('x')", "import markupsafe\nmarkupsafe.Markup('x')", "from jinja2 import Markup\n",
                     "import markupsafe as m\n", "class A:\n    def __html__(self): return ''", "from x import mark_safe\nmark_safe('x')"):
            self.assertTrue(markup_points(code), code)
        self.assertEqual(markup_points("x = 1\nprint(escape(x))"), [])
