"""W-H14: every number taken from a form or an address is read by one helper (wellformed.whole_number): ASCII digits only, no sign and no
leading zero, a length cap and a range; anything else is refused in words, the form's own way where it has one, and never a 500.
Every value is made up; nothing opens a connection."""
import os
import re
import unittest
from html import escape

import test_archive as ta
import test_harness_page as hp
import test_notes_presses as n
from chat_case import ChatCase
from qa import archive, chat
from qa.wellformed import MAX_ID, whole_number
from qa.handlers import notes

# Each is refused wherever a number is read: a superscript and an Arabic-Indic digit (str.isdigit takes both, int() refuses the
# first and reads the second as 0), leading zeros, more digits than any cap, empty, a sign, a space, a fraction.
HOSTILE = ("²", "٠", "00", "007", "9" * 5000, "", "-1", "+1", " 1", "1.5", "1e3", "0x1")
# What each form is sent: the helper's own test holds the rest of the rule.
SENT = ("²", "٠", "9" * 5000, "-1", "007")


class HelperTest(unittest.TestCase):
    def test_ascii_digits_within_the_range_are_read_and_nothing_else(self):
        self.assertEqual(whole_number("12", 1, 99), 12)
        self.assertEqual(whole_number("0", 0, 9), 0)
        self.assertEqual(whole_number("99", 1, 99), 99)
        for raw in HOSTILE + ("100", "0", "1_0", "1\x00", "1\n", "１２", None, 12, True, b"12"):
            self.assertIsNone(whole_number(raw, 1, 99), repr(raw)[:20])
        self.assertEqual(whole_number(str(MAX_ID), 1, MAX_ID), MAX_ID)
        self.assertIsNone(whole_number(str(MAX_ID + 1), 1, MAX_ID))

    def test_no_handler_reads_a_number_with_isdigit(self):
        folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qa", "handlers")
        for name in sorted(os.listdir(folder)):
            if name.endswith(".py"):
                with open(os.path.join(folder, name), encoding="utf-8") as handle:
                    self.assertNotRegex(handle.read(), r"\.is(digit|decimal|numeric)\(", name)


class NoteIdTest(n.Case):
    def test_a_note_id_that_is_not_a_number_is_said_and_nothing_changes(self):
        self.page()
        self.save(note="first")
        for raw in SENT + ("",):
            for do in ("delete", "update"):
                fields = dict(ticket="id-1", round="1", note="changed", do=do, note_id=raw)
                response = self.post("/note", inplace=True, **fields)
                self.assertEqual(response.status, 200, (do, raw[:10]))
                self.assertIn(escape(notes.NOT_A_DRAFT_NUMBER), response.text, (do, raw[:10]))
                fields["ticket"] = "id-gone"                     # a ticket no list holds: the delete that always works
                gone = self.post("/note", inplace=True, **fields)
                self.assertEqual(gone.status, 200, (do, raw[:10]))
                if do == "delete":
                    self.assertIn(escape(notes.NOT_A_DRAFT_NUMBER), gone.text, raw[:10])
        self.assertEqual([one.body for one in self.drafts()], ["first"])
        missing = self.post("/note", inplace=True, ticket="id-1", round="1", do="delete")
        self.assertIn(escape(notes.NOT_A_DRAFT_NUMBER), missing.text)
        self.post("/note", ticket="id-1", round="1", do="delete", note_id=str(self.drafts()[0].id))
        self.assertEqual(self.drafts(), [])


class SignInFormTest(n.Case):
    def test_a_sign_in_form_cookie_whose_number_is_not_one_is_a_form_out_of_date(self):
        # The cookie carries when the form ends, as a number the browser sends back; it is read before anyone has signed in.
        for raw in SENT + ("",):
            cookie = {"Cookie": "__Host-qa_signin=%s.abc" % raw}
            self.assertEqual(self.client.request("GET", "/signin", n.HOST, headers=cookie, cookies=False).status, 200, raw[:10])
            with self.assertLogs("qa", "WARNING"):          # the gate's refusal, said in the log
                posted = self.client.request("POST", "/signin", n.HOST, form={"username": "alice", "password": "x", "csrf_token": "x"},
                                             headers=cookie, cookies=False)
            self.assertEqual(posted.status, 403, raw[:10])


class ArchiveTest(ta.Case):
    def test_a_count_or_a_shown_that_is_not_a_number_in_range_is_refused_in_words(self):
        self.opened()
        for raw in SENT + ("", str(archive.LIST_BOUND + 1)):
            response = self.client.get("/archive/items?tab=p-p1&after=a-ACM-116&count=" + raw, n.HOST)
            self.assertEqual(response.status, 400, raw[:10])
            self.assertIn("count", response.text)
            response = self.client.get("/?tab=p-p1&sub=archive&shown=" + raw, n.HOST)
            self.assertEqual(response.status, 400, raw[:10])
            self.assertIn("how many of the Archive", response.text)
        self.assertEqual(self.client.get("/?tab=p-p1&sub=archive&shown=0", n.HOST).status, 400)
        self.assertEqual(self.client.get("/archive/items?tab=p-p1&after=a-ACM-116&count=10", n.HOST).status, 200)
        self.assertEqual(self.client.get("/archive/items?tab=p-p1&after=a-ACM-116", n.HOST).status, 200)     # left out: none held
        self.assertEqual(self.client.get("/?tab=p-p1&sub=archive", n.HOST).status, 200)


class HarnessRunTest(hp.HarnessPageCase):
    def test_a_run_that_is_not_a_number_is_said_on_the_page(self):
        self.seed()
        for raw in SENT:                # ("run=" is no run asked for: the list, as with none)
            response = self.client.get("/harness/?run=" + raw, hp.HOST)
            self.assertEqual(response.status, 200, raw[:10])
            self.assertIn("There is no run with that number.", response.text, raw[:10])
        self.assertNotIn("There is no run with that number.", self.listing("?run=1"))


class CeilingTest(ChatCase):
    def test_a_ceiling_that_is_not_a_number_in_range_is_refused_with_its_sentence(self):
        for raw in SENT + ("", str(chat.DAILY_CEILING_MAX + 1)):
            response = self.act("chat-ceiling", {"ceiling": raw})
            self.assertEqual(response.status, 400, raw[:10])
            self.assertIn("The daily ceiling is a whole number of messages", response.text)
        self.assertEqual(self.act("chat-ceiling", {"ceiling": " 35 "}).status, 200)         # a typed field: outer spaces are not the number


class SettingsRowsTest(ChatCase):
    def test_a_row_number_in_a_field_name_that_is_not_one_names_no_row(self):
        form = {"label_0": "A", "url_0": "https://dev.alpha.example.test/a"}
        for raw in ("007", "9" * 5000, "1000"):
            form.update({"label_" + raw: "B", "url_" + raw: "https://dev.alpha.example.test/b"})
        self.assertEqual(self.act("links", form).status, 200)
        self.assertEqual([one["label"] for one in self.files()[0]["links"]], ["A"])


if __name__ == "__main__":
    unittest.main()
