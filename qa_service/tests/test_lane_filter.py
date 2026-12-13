"""W-J23: a lane's tags are its filter, the rule (qa/lane_filter.py): what the address asks for, which cards a choice shows, the count
line's numbers, a tag that left the lane. Decides only: no request. Every value is made up."""
import unittest
from urllib.parse import parse_qs

import helpers  # noqa: F401  (the service on the path, as every test has it)

from qa import lane_filter, lanes, tabs as tab_rules

IN_REVIEW, BLOCKED, IN_PROGRESS = lanes.IN_REVIEW, lanes.BLOCKED, lanes.IN_PROGRESS


def card(identifier, lane, tags=()):
    return {"identifier": identifier, "key": "t-" + identifier, "lane": lane, "tags": sorted(tags), "mark": "m-" + identifier}


def board(*cards):
    """A board as lanes_page.lanes_of draws it: every lane in order, each with its cards."""
    return {"lanes": [{"lane": lane, "name": lane, "count": sum(1 for one in cards if one["lane"] == lane),
                       "cards": [one for one in cards if one["lane"] == lane]} for lane in lanes.LANES],
            "count": 0, "parts": [], "settling": 0, "notes": [], "tags": []}


def lane_of(drawn, lane):
    return [one for one in drawn["lanes"] if one["lane"] == lane][0]


def asked_in(value):
    """What the address of a button carries back, as the request reads it."""
    return parse_qs("tags=" + value, keep_blank_values=True)["tags"][0]


REVIEW = board(card("ACM-1", IN_REVIEW, ("fdr_qa_1",)), card("ACM-2", IN_REVIEW, ("fdr_qa_2",)),
               card("ACM-3", IN_REVIEW, ("fdr_qa_1", "bug")), card("ACM-4", IN_REVIEW), card("ACM-5", IN_REVIEW, ("fdr_qa_2",)),
               card("ACM-9", BLOCKED, ("fdr_question",)))


class AddressTest(unittest.TestCase):
    def test_a_choice_is_written_short_and_read_back(self):
        choice = {IN_REVIEW: frozenset({"fdr_qa_1", "fdr_qa_2"}), BLOCKED: frozenset({"fdr_question", lane_filter.NO_TAG})}
        written = lane_filter.encode(choice)
        self.assertEqual(written, "in_review:fdr_qa_1,fdr_qa_2;blocked:fdr_question,~")
        self.assertEqual(lane_filter.parse(written), choice)
        self.assertEqual(lane_filter.encode({}), "")

    def test_in_an_address_it_stays_readable(self):
        choice = {IN_REVIEW: frozenset({"fdr_qa_1", lane_filter.NO_TAG})}
        self.assertEqual(tab_rules.address("p-p1", tags=lane_filter.encode(choice)), "/?tab=p-p1&tags=in_review:fdr_qa_1,~")
        self.assertEqual(tab_rules.address("p-p1", tags=""), "/?tab=p-p1")

    def test_any_tag_the_board_names_goes_through_the_address_and_back(self):
        odd = ("a,b", "a:b", "a;b", "~", "no tag", "%41", "<b>&", "naïve", "a b", "a+b", "x=y&tags=z", "#top")
        for tag in odd:
            with self.subTest(tag=tag):
                choice = {IN_REVIEW: frozenset({tag})}
                address = tab_rules.address("p-p1", tags=lane_filter.encode(choice))
                self.assertNotIn("#", address)
                self.assertEqual(lane_filter.parse(parse_qs(address.split("?", 1)[1], keep_blank_values=True)["tags"][0]), choice)
        # The tag literally named as the sentinel is not "no tag", and "no tag" is not a tag of that name.
        self.assertNotEqual(lane_filter.parse(lane_filter.encode({IN_REVIEW: frozenset({"~"})})), {IN_REVIEW: frozenset({lane_filter.NO_TAG})})

    def test_what_is_not_a_choice_is_ignored_never_an_error(self):
        for raw in ("", None, 7, "nonsense", "done:fdr_qa_1", "in_review", "in_review:", ":fdr_qa_1", ";;", "in_review:%zz,%",
                    "IN_REVIEW:fdr_qa_1", "x" * (lane_filter.MAX_ASKED + 1)):
            with self.subTest(raw=raw):
                found = lane_filter.parse(raw)
                self.assertTrue(all(lane in lanes.LANES for lane in found), found)
        self.assertEqual(lane_filter.parse("done:fdr_qa_1;in_review:fdr_qa_1"), {IN_REVIEW: frozenset({"fdr_qa_1"})})
        self.assertEqual(lane_filter.parse("in_review:fdr_qa_1;in_review:fdr_qa_2"), {IN_REVIEW: frozenset({"fdr_qa_1", "fdr_qa_2"})})
        self.assertEqual(lane_filter.parse("in_review:%ff,%ED%A0%BD"), {})          # bytes that are no text name no tag

    def test_past_its_most_characters_nothing_is_read_whatever_it_names(self):
        # The bound on what one address can have the service read, and on the poll's memo key made of it (handlers/fresh._tags_key).
        most = "%s:fdr_qa_1,%s" % (IN_REVIEW, "x" * (lane_filter.MAX_ASKED - len(IN_REVIEW) - 10))
        self.assertEqual(len(most), lane_filter.MAX_ASKED)
        self.assertEqual(len(lane_filter.parse(most)[IN_REVIEW]), 2)
        self.assertEqual(lane_filter.parse(most + "x"), {})

    def test_a_choice_read_and_written_again_reads_the_same(self):
        # The poll's memo is keyed by encode(parse(asked)): two addresses share a key only when they ask the same choice.
        for raw in ("%s:b,a;%s:~;%s:c,b" % (IN_REVIEW, BLOCKED, IN_REVIEW), "%s:%%41,A,%%2541,~,%%7E" % IN_REVIEW,
                    "%s:a b,a+b,\u00e9,%%C3%%A9;%s:%%00,%%0A,%%zz,%%,%%%%" % (IN_PROGRESS, BLOCKED)):
            with self.subTest(raw=raw):
                asked = lane_filter.parse(raw)
                self.assertTrue(asked)
                self.assertEqual(lane_filter.parse(lane_filter.encode(asked)), asked)
        self.assertEqual(lane_filter.encode(lane_filter.parse("%s:b,a;x:y;%s:a" % (IN_REVIEW, IN_REVIEW))), "%s:a,b" % IN_REVIEW)


class ChoiceTest(unittest.TestCase):
    def test_a_lane_carries_its_cards_tags_and_no_tag_where_a_card_has_none(self):
        carried = lane_filter.carried([REVIEW])
        self.assertEqual(carried[IN_REVIEW], {"fdr_qa_1", "fdr_qa_2", "bug", lane_filter.NO_TAG})
        self.assertEqual(carried[BLOCKED], {"fdr_question"})
        self.assertEqual(carried.get(IN_PROGRESS, set()), set())

    def test_a_tag_that_left_the_lane_drops_out_of_the_choice(self):
        asked = {IN_REVIEW: frozenset({"fdr_qa_1", "gone"}), BLOCKED: frozenset({"fdr_qa_1"}), IN_PROGRESS: frozenset({"dev_build"})}
        self.assertEqual(lane_filter.chosen(asked, lane_filter.carried([REVIEW])), {IN_REVIEW: frozenset({"fdr_qa_1"})})

    def test_the_lane_is_the_lane_on_every_tab(self):
        other = board(card("ACM-7", IN_REVIEW, ("other",)))
        asked = {IN_REVIEW: frozenset({"other", "fdr_qa_1"})}
        self.assertEqual(lane_filter.chosen(asked, lane_filter.carried([REVIEW, other])), asked)


class NarrowTest(unittest.TestCase):
    def value_of(self, lane, word):
        return [one for one in lane["filter"]["buttons"] if one["words"] == word][0]

    def test_with_none_on_every_card_shows_and_each_tag_is_a_button_with_its_count(self):
        drawn = lane_filter.narrow(REVIEW, {})
        review = lane_of(drawn, IN_REVIEW)
        self.assertEqual([(one["words"], one["count"], one["on"]) for one in review["filter"]["buttons"]],
                         [("bug", 1, False), ("fdr_qa_1", 2, False), ("fdr_qa_2", 2, False), ("no tag", 1, False)])
        self.assertFalse(any(one.get("hidden") for one in review["cards"]))
        self.assertEqual((review["filter"]["on"], review["filter"]["shown"], review["count"]), (False, 5, 5))
        self.assertNotIn("filter", lane_of(drawn, IN_PROGRESS))          # an empty lane has no tags to list
        self.assertEqual(drawn["tag_filter"], "")

    def test_one_on_shows_the_cards_carrying_it_and_the_lane_says_how_many_of_how_many(self):
        choice = {IN_REVIEW: frozenset({"fdr_qa_1"})}
        review = lane_of(lane_filter.narrow(REVIEW, choice), IN_REVIEW)
        shown = [one["identifier"] for one in review["cards"] if not one.get("hidden")]
        self.assertEqual(shown, ["ACM-1", "ACM-3"])
        self.assertEqual([one["identifier"] for one in review["cards"]], ["ACM-1", "ACM-2", "ACM-3", "ACM-4", "ACM-5"])   # none moves
        self.assertEqual((review["filter"]["on"], review["filter"]["shown"], review["count"]), (True, 2, 5))
        self.assertTrue(self.value_of(review, "fdr_qa_1")["on"])

    def test_several_on_show_the_cards_carrying_any_of_them_no_tag_works_like_a_tag(self):
        choice = {IN_REVIEW: frozenset({"fdr_qa_2", lane_filter.NO_TAG})}
        review = lane_of(lane_filter.narrow(REVIEW, choice), IN_REVIEW)
        self.assertEqual([one["identifier"] for one in review["cards"] if not one.get("hidden")], ["ACM-2", "ACM-4", "ACM-5"])
        self.assertEqual(review["filter"]["shown"], 3)

    def test_a_lanes_filter_narrows_that_lane_only(self):
        drawn = lane_filter.narrow(REVIEW, {IN_REVIEW: frozenset({"fdr_qa_1"})})
        self.assertFalse(any(one.get("hidden") for one in lane_of(drawn, BLOCKED)["cards"]))
        self.assertFalse(lane_of(drawn, BLOCKED)["filter"]["on"])
        self.assertEqual([one["lane"] for one in drawn["lanes"]], list(lanes.LANES))
        for key in ("count", "parts", "settling", "notes", "tags"):
            self.assertEqual(drawn[key], REVIEW[key])
        self.assertNotIn("hidden", lane_of(REVIEW, IN_REVIEW)["cards"][1])          # the board handed in is not changed

    def test_each_button_leads_to_the_choice_with_it_switched(self):
        choice = {IN_REVIEW: frozenset({"fdr_qa_1"}), BLOCKED: frozenset({"fdr_question"})}
        drawn = lane_filter.narrow(REVIEW, choice)
        review = lane_of(drawn, IN_REVIEW)
        self.assertEqual(lane_filter.parse(asked_in(self.value_of(review, "fdr_qa_2")["value"])),
                         {IN_REVIEW: frozenset({"fdr_qa_1", "fdr_qa_2"}), BLOCKED: frozenset({"fdr_question"})})
        self.assertEqual(lane_filter.parse(asked_in(self.value_of(review, "fdr_qa_1")["value"])), {BLOCKED: frozenset({"fdr_question"})})
        self.assertEqual(lane_filter.parse(asked_in(self.value_of(review, "no tag")["value"])),
                         {IN_REVIEW: frozenset({"fdr_qa_1", lane_filter.NO_TAG}), BLOCKED: frozenset({"fdr_question"})})
        self.assertEqual(self.value_of(lane_of(drawn, BLOCKED), "fdr_question")["value"], "in_review:fdr_qa_1")
        self.assertEqual(drawn["tag_filter"], "in_review:fdr_qa_1;blocked:fdr_question")

    def test_a_choice_of_a_tag_this_boards_lane_lacks_shows_every_card_there(self):
        # The choice is the page's (a lane on another tab carries the tag): here, none of it is on, and nothing is hidden.
        review = lane_of(lane_filter.narrow(REVIEW, {IN_REVIEW: frozenset({"other"})}), IN_REVIEW)
        self.assertEqual((review["filter"]["on"], review["filter"]["shown"]), (False, 5))
        self.assertFalse(any(one["on"] for one in review["filter"]["buttons"]))
        self.assertEqual(self.value_of(review, "bug")["value"], "in_review:bug,other")


if __name__ == "__main__":
    unittest.main()
