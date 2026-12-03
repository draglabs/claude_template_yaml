"""The env file: a model of compose's dotenv reader, and a writer proved against it.

The model is this project's reading of compose's reader (see slots/dotenv.py). It is NOT compose:
the claim "round-trips through compose" is unverified until it runs against real compose.
"""
import itertools
import re
import unittest

from slots.dotenv import dotenv_text, dotenv_value


def model_read(rest):
    """The value compose's reader would return for the text after `NAME=` (the model)."""
    if rest[:1] in ("'", '"'):
        quote = rest[0]
        for i in range(1, len(rest)):
            if rest[i] != quote or rest[i - 1] == "\\":
                continue
            body = rest[:i].lstrip(quote).rstrip(quote)
            if rest[i + 1:].strip():
                raise AssertionError("text after the closing quote: %r" % rest)
            if quote == '"':
                body = _expand(_unescape(body))
            return body
        raise AssertionError("no closing quote: %r" % rest)
    value = rest.split(" #")[0].strip()
    return _expand(value)


def _unescape(text):
    text = re.sub(r"\\.", lambda m: {"\\n": "\n", "\\r": "\r"}.get(m.group(0), m.group(0)), text)
    return re.sub(r"\\([^$])", r"\1", text)


def _expand(text):
    out, i = [], 0
    while i < len(text):
        if text[i] == "\\" and text[i + 1:i + 2] == "$":
            out.append("$")
            i += 2
        elif text[i] == "$":
            raise AssertionError("an unescaped $ would be interpolated: %r" % text)
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def carries(value):
    return not (value.endswith("\\") or ("'" in value and value.endswith('"')))


class DotenvTests(unittest.TestCase):
    def test_a_table_of_awkward_values(self):
        table = ["", "plain", "/srv/x:1", "a b", " lead", "trail ", "a #b", "#", "$HOME", "${X}", "$$", "$", "a$",
                 "'", "''", '"', '""', "it's", "say \"hi\"", "a\\b", "\\", "a\\nb", "\\n", "\\$", "\\\\$", "$\\",
                 "'\"'", "\"'\"", "x'y\"z", "caf\u00e9", "\U0001F600", "a=b", "=", "a;b|c&d", "`x`", "x # y $z 'q' \"r\" \\s"]
        for value in table:
            if not carries(value):
                with self.assertRaises(ValueError, msg=repr(value)):
                    dotenv_value(value)
                continue
            self.assertEqual(model_read(dotenv_value(value)), value, repr(value))

    def test_every_short_string_over_the_awkward_alphabet(self):
        alphabet = ["a", " ", "#", "$", "'", '"', "\\", "{", "=", "\u00e9"]
        refused = carried = 0
        for n in range(0, 5):
            for chars in itertools.product(alphabet, repeat=n):
                value = "".join(chars)
                if carries(value):
                    self.assertEqual(model_read(dotenv_value(value)), value, repr(value))
                    carried += 1
                else:
                    with self.assertRaises(ValueError, msg=repr(value)):
                        dotenv_value(value)
                    refused += 1
        self.assertGreater(carried, 5000)
        self.assertGreater(refused, 1000)

    def test_the_form_chosen(self):
        self.assertEqual(dotenv_value("abc/1:2"), "abc/1:2")                       # bare
        self.assertEqual(dotenv_value(""), "''")
        self.assertEqual(dotenv_value("a $b #c"), "'a $b #c'")                      # single quotes
        self.assertEqual(dotenv_value("it's $x"), "\"it's \\$x\"")                  # double, escaped
        self.assertEqual(dotenv_value('a\\b\'"c'), '"a\\\\b\'\\"c"')

    def test_control_characters_are_refused(self):
        for value in ("a\nb", "a\rb", "a\x00b", "a\x1bb", "a\u2028b"):
            with self.assertRaises(ValueError):
                dotenv_value(value)

    def test_a_file_is_one_line_per_name_and_cannot_gain_a_name(self):
        text = dotenv_text({"B": "x y", "A": "1"})
        self.assertEqual(text, "A=1\nB='x y'\n")
        for value in ("a\nCOMPOSE_FILE=/x", "'\nX=1"):
            with self.assertRaises(ValueError):
                dotenv_text({"A": value})
