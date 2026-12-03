import unittest

import helpers  # noqa: F401  (puts qa on the path)
from qa import pages, text


class AddressesTest(unittest.TestCase):
    def test_an_http_address_becomes_a_link_that_opens_in_a_new_tab(self):
        out = text.addresses("Open https://app.example.test/x now.")
        self.assertIn('<a href="https://app.example.test/x" target="_blank" rel="noopener noreferrer">https://app.example.test/x</a> now.', out)

    def test_the_sentence_punctuation_stays_outside_the_link(self):
        self.assertIn('x</a>.', text.addresses("see https://a.example.test/x."))
        self.assertIn('(a_(b)_c)</a>)', text.addresses("(https://a.example.test/(a_(b)_c))"))

    def test_other_schemes_and_bare_names_stay_words(self):
        out = text.addresses("javascript:alert(1) data:text/html,x david@example.test")
        self.assertNotIn("<a ", out)

    def test_markup_in_the_text_is_escaped(self):
        out = text.addresses('<script>alert(1)</script> https://a.example.test/"><img>')
        self.assertNotIn("<script>", out)
        self.assertNotIn("<img>", out)
        self.assertIn("&lt;script&gt;", out)


class TrimTest(unittest.TestCase):
    def test_trimming_a_long_run_of_closing_brackets_counts_each_bracket_once(self):
        calls = []

        class Counting(str):
            def count(self, *args):
                calls.append(args)
                return super().count(*args)

        found = Counting("https://a.example.test/x" + ")" * 80_000)
        address, punctuation = text._without_the_punctuation(found)
        self.assertEqual((address, punctuation), ("https://a.example.test/x", ")" * 80_000))
        self.assertLessEqual(len(calls), 6)             # a fixed number of counts, however long the run

    def test_a_matched_bracket_stays_and_an_unmatched_one_goes(self):
        self.assertEqual(text._without_the_punctuation("https://a.example.test/f(x)"), ("https://a.example.test/f(x)", ""))
        self.assertEqual(text._without_the_punctuation("https://a.example.test/f(x))."), ("https://a.example.test/f(x)", ")."))


class CommentLinksTest(unittest.TestCase):
    def test_a_markdown_link_to_the_board_is_resolved_against_the_boards_address(self):
        out = text.comment_links("See [ACM-7](/ACM/issues/ACM-7).", "https://board.example.test")
        self.assertIn('<a href="https://board.example.test/ACM/issues/ACM-7" target="_blank" rel="noopener noreferrer">ACM-7</a>', out)

    def test_a_link_with_another_scheme_or_no_host_stays_the_characters_typed(self):
        for bad in ("[x](javascript:alert(1))", "[x](//evil.example.test/a)", "[x](data:text/html,a)", "[x](#frag)"):
            self.assertNotIn("<a ", text.comment_links(bad, "https://board.example.test"), bad)

    def test_the_link_text_and_everything_around_it_are_escaped(self):
        out = text.comment_links('<b>[<i>](https://a.example.test/x) [a&b](/p)</b>', "https://board.example.test")
        self.assertNotIn("<b>", out)
        self.assertNotIn("<i>", out)
        self.assertIn("a&amp;b", out)

    def test_without_a_board_address_a_root_relative_link_stays_words(self):
        self.assertNotIn("<a ", text.comment_links("[x](/ACM/issues/ACM-7)", ""))

    def test_both_are_filters_of_the_one_template_environment(self):
        out = pages.ENVIRONMENT.from_string("{{ t|comment_links(b) }}|{{ t|addresses }}").render(
            t="<u>https://a.example.test/x", b="https://board.example.test")
        self.assertNotIn("<u>", out)
        self.assertEqual(out.count("<a "), 2)


if __name__ == "__main__":
    unittest.main()
