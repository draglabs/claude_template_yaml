"""Settings page: a removed user's drafts, the links form's rows, and a bracketed host."""
import re

import helpers
from qa.registry import ConfigError, https_url
from settings_case import ALPHA, GOOD, SettingsCase


class RemovedUserTest(SettingsCase):
    def test_a_removed_users_drafts_go_with_them_and_do_not_come_back_with_the_same_name(self):
        self.sign_in()
        store = self.store()
        store.save_draft("bob", "id-1", "1", "bob's unsent note", self.clock())
        claimed = store.claim_drafts("bob", "id-1", "1", "tok")                 # one a request holds
        store.save_draft("bob", "id-1", "1", "held one", self.clock())
        store.hold_claim("tok")
        store.save_draft("alice", "id-1", "1", "alice's note", self.clock())
        self.assertEqual(len(claimed), 1)
        self.assertEqual(self.act("user/remove", {"username": "bob"}).status, 200)
        self.assertEqual(store.drafts_of("bob"), [])
        self.assertEqual([d.body for d in store.drafts_of("alice")], ["alice's note"])
        self.act("user", {"username": "bob", "password": "bob has a long password", "confirm": "bob has a long password"})
        self.assertEqual(store.drafts_of("bob"), [])


class LinksFormTest(SettingsCase):
    def page(self):
        self.sign_in()
        return self.client.get("/settings", ALPHA).text

    def rows(self, text):
        links = text[text.index("The bubble's links"):text.index("Release buttons and look")]
        return (sorted(set(re.findall(r'name="label_(\d+)"', links))), sorted(set(re.findall(r'name="remove_(\d+)"', links))))

    def test_one_row_for_each_link_and_one_empty_row_to_add_each_existing_row_with_a_remove_control(self):
        self.assertEqual(self.rows(self.page()), (["0"], []))
        self.sign_in()
        self.act("links", {"label_0": "A", "url_0": "https://dev.alpha.example.test/a", "label_1": "B", "url_1": "https://dev.alpha.example.test/b"})
        self.assertEqual(self.rows(self.client.get("/settings", ALPHA).text), (["0", "1", "2"], ["0", "1"]))

    def test_a_row_marked_for_removal_is_dropped_and_the_others_stay(self):
        self.sign_in()
        self.act("links", {"label_0": "A", "url_0": "https://dev.alpha.example.test/a", "label_1": "B", "url_1": "https://dev.alpha.example.test/b"})
        self.act("links", {"label_0": "A", "url_0": "https://dev.alpha.example.test/a", "label_1": "B", "url_1": "https://dev.alpha.example.test/b",
                           "remove_0": "yes", "label_2": "", "url_2": ""})
        self.assertEqual([(l["label"]) for l in self.files()[0]["links"]], ["B"])
        self.act("links", {"label_0": "B", "url_0": "https://dev.alpha.example.test/b", "remove_0": "yes"})
        self.assertEqual(self.files()[0]["links"], [])




import unittest


class BracketTest(unittest.TestCase):
    def test_a_bracket_anywhere_in_the_authority_is_refused(self):
        for address in ("https://[v1.x]/", "https://exa[mple.test/", "https://example].test/", "https://example.test[1]/", "https://[::1]/",
                        "https://user@[v1.x]/"):
            with self.assertRaises(ConfigError, msg=address):
                https_url(address, "board.base_url")

    def test_an_ordinary_name_is_still_kept(self):
        self.assertEqual(https_url("https://board.example.test/path", "board.base_url"), "https://board.example.test/path")


class BracketOnThePageTest(SettingsCase):
    def test_the_page_refuses_it_with_the_loaders_sentence(self):
        self.sign_in()
        before = self.files()
        response = self.act("git-api", {"git_api_url": "https://[v1.x]/api/v4"})
        self.assertEqual(response.status, 400)
        self.assertIn("letters, digits, dots and hyphens", response.text)
        self.assertEqual(self.files(), before)
