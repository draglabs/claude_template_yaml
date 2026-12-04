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
        out = text.addresses("javascript:alert(1) data:text/html,x david@example.test http://a.example.test/x")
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


class LinkTargetTest(unittest.TestCase):
    def test_an_https_address_and_a_root_relative_address_on_the_board_are_the_only_targets(self):
        self.assertEqual(text.link_target("https://a.example.test/x?y=1#z"), "https://a.example.test/x?y=1#z")
        self.assertEqual(text.link_target("https://a.example.test:8443"), "https://a.example.test:8443")
        self.assertEqual(text.link_target("/ACM/issues/ACM-7", "https://board.example.test/"), "https://board.example.test/ACM/issues/ACM-7")

    def test_every_other_target_is_nothing(self):
        for bad in ("http://a.example.test/", "javascript:alert(1)", "//evil.example.test/a", "/\\evil.example.test", "#frag", "",
                    "https://user@a.example.test/", "https://a.example.test\\x", "https://a.example.test/ x", "https://a.example.test/\x00",
                    "https://a.example.test:70000/", "https://ex\u00e4mple.test/", "https://a.example.test/\"", "https://", "https:///x",
                    "https://a.example.test/" + "x" * 2000, None, 5):
            self.assertEqual(text.link_target(bad, "https://board.example.test"), "", repr(bad)[:40])

    def test_a_root_relative_address_without_a_board_is_nothing(self):
        self.assertEqual(text.link_target("/ACM/issues/ACM-7", ""), "")


class AddressesFilterTest(unittest.TestCase):
    def test_it_is_a_filter_of_the_one_template_environment(self):
        out = pages.ENVIRONMENT.from_string("{{ t|addresses }}").render(t="<u>https://a.example.test/x")
        self.assertNotIn("<u>", out)
        self.assertEqual(out.count("<a "), 1)

    def test_it_draws_no_marks(self):
        self.assertEqual(str(text.addresses("**a** `b` # c")), "**a** `b` # c")


if __name__ == "__main__":
    unittest.main()
