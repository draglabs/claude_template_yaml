"""W-J23: a lane's tags are its filter, through the WSGI app against the fake board, the switch `lane-tag-filter` off and on. Every value
is made up.

The board of tn.Case and lane_board, on App's tab: In Review holds ACM-1 (fdr_qa_1), ACM-2 (fdr_qa_2) and ACM-42 (no tag); In Progress
ACM-41 (no tag); Blocked ACM-43 (no tag, it waits on ACM-41). The Planning tab's Blocked lane holds ACM-20 (fdr_question)."""
import json
import re

from markupsafe import escape

import helpers  # noqa: F401  (the service on the path)
import switch_help
import test_lanes_board as tb
import test_lanes_refresh as tl
import test_view_page as tv
from qa import lane_filter, switches, version_memo

HOST = tb.HOST
ONE = "in_review:fdr_qa_1"
BUTTON = re.compile(r'<button class="qa-lane-tag" type="submit" name="tags" value="([^"]*)" aria-pressed="(true|false)" '
                    r'data-qa-lane-tag="([^"]+)"><bdi>([^<]*)</bdi> <span class="qa-lane-tag-n">(\d+)<')


def lane_of(board, name):
    found = re.search(r'<section class="qa-lane" aria-labelledby="[^"]+">\s*<div class="qa-lane-head[^"]*">\s*<p class="qa-lane-whose">[^<]*</p>'
                      r'\s*<h3 id="[^"]+"><span class="qa-lane-n">\d</span> <button class="qa-lane-name"[^>]*>%s</button></h3>.*?</section>' % re.escape(name), board, re.S)
    assert found, name
    return found.group(0)


def buttons(lane):
    return [(words, int(count), pressed == "true", value) for value, pressed, _, words, count in BUTTON.findall(lane)]


def hidden(board, identifier):
    card = tb.card_of(board, identifier)
    assert card is not None, identifier
    return bool(re.match(r'<li class="qa-card" data-qa-card="[^"]+" data-qa-card-mark="[^"]+" hidden>', card))


class Case(tb.BoardCase):
    def on(self, state=True):
        self.store().set_switch(lane_filter.SWITCH, state)

    def drawn(self, path):
        return tb.board_of(self.page(path=path), "p-p1")


class DeclaredTest(Case):
    def test_the_switch_is_declared_with_its_sentence_item_and_date(self):
        found = switches.find(lane_filter.SWITCH)
        self.assertIsNotNone(found)
        self.assertEqual((found.name, found.item, found.added), ("lane-tag-filter", "W-J23", "2026-12-12"))
        self.assertTrue(found.sentence.strip())
        self.assertFalse(switches.is_on(self.project(), lane_filter.SWITCH))          # it ships off


class OffTest(Case):
    def test_off_any_choice_in_the_address_is_ignored_and_the_page_is_as_it_was(self):
        for path in ("/?tab=p-p1", "/view/board?tab=p-p1", "/view/version", "/?tab=p-p1&card=ACM-1", "/?tab=p-p1&frame=1"):
            with self.subTest(path):
                plain = self.client.get(path, HOST).text
                joined = "&" if "?" in path else "?"
                for asked in (ONE, "in_review:fdr_qa_1,fdr_qa_2;blocked:~", "nonsense"):
                    self.assertEqual(self.client.get(path + joined + "tags=" + asked, HOST).text, plain)
        text = self.page(path="/?tab=p-p1&tags=" + ONE)
        for word in ("qa-lane-tag", "data-qa-tags", "tags="):
            self.assertNotIn(word, text)
        self.assertNotRegex(text, r'data-qa-card-mark="[^"]+" hidden')


class ButtonsTest(Case):
    def test_each_lane_lists_the_tags_its_cards_carry_with_counts_none_on(self):
        self.on()
        board = self.drawn("/?tab=p-p1")
        self.assertEqual(buttons(lane_of(board, "In Review")),
                         [("fdr_qa_1", 1, False, "in_review:fdr_qa_1"), ("fdr_qa_2", 1, False, "in_review:fdr_qa_2"),
                          ("no tag", 1, False, "in_review:~")])
        self.assertEqual(buttons(lane_of(board, "In Progress")), [("no tag", 1, False, "in_progress:~")])
        self.assertEqual(buttons(lane_of(board, "Backlog")), [])                       # no card, no tag to list
        for identifier in ("ACM-1", "ACM-2", "ACM-42", "ACM-41", "ACM-43"):
            self.assertFalse(hidden(board, identifier), identifier)
        self.assertNotIn("qa-lane-count-of", board)

    def test_a_button_is_a_form_of_the_page_kept_whole_so_it_works_without_script(self):
        self.on()
        review = lane_of(self.drawn("/?tab=p-p1"), "In Review")
        form = re.search(r'<form class="qa-lane-tags" method="get" action="/" aria-label="([^"]+)">(.*?)</form>', review, re.S)
        self.assertIsNotNone(form)
        self.assertEqual(form.group(1), "Filter In Review by tag")
        self.assertIn('<input type="hidden" name="tab" value="p-p1">', form.group(2))
        self.assertIn('<span class="qa-lane-tag-n">1</span><span class="qa-sr"> ticket</span></button>', form.group(2))

    def test_the_done_lane_has_no_buttons(self):
        self.on()
        board = self.drawn("/?tab=p-p1&tags=" + ONE)
        done = board[board.index('<section class="qa-lane qa-lane-complete'):]
        self.assertNotIn("qa-lane-tag", done)


class NarrowedTest(Case):
    def test_one_on_shows_the_cards_carrying_it_and_the_lane_says_how_many_of_how_many(self):
        self.on()
        board = self.drawn("/?tab=p-p1&tags=" + ONE)
        review = lane_of(board, "In Review")
        self.assertEqual([(one[0], one[2]) for one in buttons(review)], [("fdr_qa_1", True), ("fdr_qa_2", False), ("no tag", False)])
        self.assertEqual([one[3] for one in buttons(review)], ["", "in_review:fdr_qa_1,fdr_qa_2", "in_review:fdr_qa_1,~"])
        self.assertEqual((hidden(board, "ACM-1"), hidden(board, "ACM-2"), hidden(board, "ACM-42")), (False, True, True))
        self.assertIn('<p class="qa-lane-count qa-lane-count-of">1 of 3<span class="qa-sr"> tickets shown</span></p>', review)
        # Every other lane is as it was: no card hidden, its own count.
        self.assertFalse(hidden(board, "ACM-41") or hidden(board, "ACM-43"))
        self.assertEqual(board.count("qa-lane-count-of"), 1)
        # "1 of 3" beside a lane's name leaves it too little room at 1100 px: the count has a line of its own under it.
        self.assertRegex(self.page(path="/?tab=p-p1&tags=" + ONE), r"\.qa-lane-head \.qa-lane-count-of \{ grid-column: 1 / -1; grid-row: 3;")
        # A card is laid out by its class (display: flex), which the `hidden` attribute alone does not undo: the filter's own rule does,
        # and it comes with the board's head, so a page drawn before the switch was on gets it with the first fragment.
        fragment = self.client.get("/view/board?tab=p-p1&tags=" + ONE, HOST).text
        self.assertIn(".qa-card[hidden] { display: none; }", fragment[fragment.index("data-qa-board-head"):fragment.index("<!-- board head -->")])

    def test_several_on_show_any_and_no_tag_works_like_a_tag(self):
        self.on()
        board = self.drawn("/?tab=p-p1&tags=in_review:fdr_qa_2,~")
        self.assertEqual((hidden(board, "ACM-1"), hidden(board, "ACM-2"), hidden(board, "ACM-42")), (True, False, False))
        self.assertIn(">2 of 3<", lane_of(board, "In Review"))

    def test_no_card_moves_no_count_at_the_head_changes_no_lane_hides(self):
        self.on()
        plain, narrowed = self.page(path="/?tab=p-p1"), self.page(path="/?tab=p-p1&tags=in_review:fdr_qa_1;in_progress:~;blocked:~")
        head = r'<div class="qa-board-head">.*?</div>\s*<a class="qa-btn qa-board-new"'
        tabs = r'data-qa-tab="([^"]+)"[^>]*><bdi>[^<]*</bdi> <span class="qa-count">(\d+)<'
        self.assertEqual(re.findall(tabs, narrowed), re.findall(tabs, plain))
        self.assertEqual(re.search(head, tb.board_of(narrowed, "p-p1"), re.S).group(0), re.search(head, tb.board_of(plain, "p-p1"), re.S).group(0))
        cards = r'<section class="qa-lane"[^>]*>|data-qa-card="(t-[^"]+)"'
        self.assertEqual(re.findall(cards, tb.board_of(narrowed, "p-p1")), re.findall(cards, tb.board_of(plain, "p-p1")))
        self.assertEqual(narrowed.count('<section class="qa-lane"'), plain.count('<section class="qa-lane"'))
        # The stacked list is today's sections, whatever the choice.
        for identifier in ("ACM-1", "ACM-2"):
            self.assertEqual(tb.article_of(narrowed, identifier), tb.article_of(plain, identifier))

    def test_the_lane_is_the_lane_on_every_tab(self):
        # The Planning tab's Blocked lane carries fdr_question; App's carries no tag: chosen, each tab's lane is narrowed by what it carries.
        self.on()
        text = self.page(path="/?tab=p-p1&tags=blocked:fdr_question")
        self.assertFalse(hidden(tb.board_of(text, "p-p1"), "ACM-43"))
        self.assertEqual(buttons(lane_of(tb.board_of(text, "p-p1"), "Blocked")), [("no tag", 1, False, "blocked:fdr_question,~")])
        self.assertEqual(buttons(lane_of(tb.board_of(text, "planning"), "Blocked")), [("fdr_question", 1, True, "")])


class AddressTest(Case):
    def refresh_attrs(self, text):
        return re.search(r'<div id="qa-refresh"[^>]*>', text).group(0)

    def test_the_choice_is_kept_in_the_addresses_the_page_draws(self):
        self.on()
        text = self.page(path="/?tab=p-p1&tags=" + ONE)
        self.assertIn('data-qa-tags="%s"' % ONE, self.refresh_attrs(text))
        for tab in ("p-p1", "p-p2", "planning"):
            self.assertIn('href="/?tab=%s&amp;tags=%s" data-qa-tab="%s"' % (tab, ONE, tab), text)
        plain = self.page(path="/?tab=p-p1")
        self.assertIn('data-qa-tags=""', self.refresh_attrs(plain))
        self.assertIn('href="/?tab=p-p1" data-qa-tab="p-p1"', plain)

    def test_an_unknown_lane_or_tag_is_ignored_never_an_error(self):
        self.on()
        plain = self.page(path="/?tab=p-p1")
        for asked in ("done:fdr_qa_1", "in_review:nothing", "nonsense", "in_review:%25zz", "x" * 9000, "in_review:%3Cb%3E"):
            with self.subTest(asked=asked[:30]):
                response = self.client.get("/?tab=p-p1&tags=" + asked, HOST)
                self.assertEqual(response.status, 200)
                self.assertEqual(response.text, plain)

    def test_a_tag_that_left_drops_out_of_the_choice_and_of_every_address_written(self):
        self.on()
        text = self.page(path="/?tab=p-p1&tags=in_review:fdr_qa_1,gone")
        self.assertIn('data-qa-tags="%s"' % ONE, self.refresh_attrs(text))
        self.assertNotIn("gone", text)

    def test_the_fragment_and_the_poll_carry_it_and_share_the_pages_version(self):
        self.on()
        for asked in ("", ONE, "in_review:fdr_qa_2,~", "blocked:fdr_question"):
            with self.subTest(asked=asked):
                query = "&tags=" + asked if asked else ""
                page = self.page(path="/?tab=p-p1" + query)
                drawn = re.search(r'id="qa-refresh"[^>]*data-qa-version="([^"]+)"', page).group(1)
                for _ in range(2):                   # the second from the memo, checked against a build (QA_VERSION_MEMO_CHECK)
                    polled = json.loads(self.client.get("/view/version?x=1" + query, HOST).text)["version"]
                    self.assertEqual(polled, drawn)
                fragment = self.client.get("/view/board?tab=p-p1" + query, HOST).text
                self.assertEqual(re.search(r'data-qa-version="([^"]+)"', fragment).group(1), drawn)
                self.assertEqual(tb.board_of(fragment, "p-p1"), tb.board_of(page, "p-p1"))
        versions = {json.loads(self.client.get("/view/version?tags=" + asked, HOST).text)["version"] for asked in ("", ONE, "in_review:fdr_qa_2")}
        self.assertEqual(len(versions), 3)

    def test_a_choice_whose_tag_leaves_moves_the_version_and_one_that_stays_does_not(self):
        self.on()
        before = json.loads(self.client.get("/view/version?tags=" + ONE, HOST).text)["version"]
        self.clock.forward(5)
        self.assertEqual(json.loads(self.client.get("/view/version?tags=" + ONE, HOST).text)["version"], before)
        self.board.open_rows[0] = tl.open_row(1, "in_review", None, (tv.L2,), assigneeUserId="u-founder")
        self.board.issues["id-1"]["labels"] = [tv.L2]
        self.board.rows_by_label["label-1"], self.board.rows_by_label["label-2"] = [], [tv.row(1, (tv.L2,)), tv.row(2, (tv.L2,))]
        self.refresh()
        after = self.page(path="/?tab=p-p1&tags=" + ONE)
        self.assertNotEqual(json.loads(self.client.get("/view/version?tags=" + ONE, HOST).text)["version"], before)
        self.assertIn('data-qa-tags=""', self.refresh_attrs(after))
        self.assertNotIn("qa-lane-count-of", tb.board_of(after, "p-p1"))

    def test_the_bubbles_window_has_no_filter_and_ignores_the_choice(self):
        self.on()
        framed = self.page(path="/?tab=p-p1&frame=1")
        self.assertEqual(self.page(path="/?tab=p-p1&frame=1&tags=" + ONE), framed)
        for word in ("qa-lane-tag", "data-qa-tags", "tags="):
            self.assertNotIn(word, framed)
        self.assertNotRegex(framed, r'data-qa-card-mark="[^"]+" hidden')
        self.assertEqual(self.client.get("/view/board?tab=p-p1&frame=1&tags=" + ONE, HOST).text,
                         self.client.get("/view/board?tab=p-p1&frame=1", HOST).text)

    def test_a_choice_costs_no_call_to_the_board(self):
        self.on()
        self.page(path="/?tab=p-p1")
        self.fake.run_behind()
        self.board.calls.clear()
        self.page(path="/?tab=p-p1&tags=" + ONE)
        self.client.get("/view/board?tab=p-p1&tags=" + ONE, HOST)
        self.client.get("/view/version?tags=" + ONE, HOST)
        self.fake.run_behind()
        self.assertEqual(self.board.calls, [])


class MemoTest(Case):
    """The poll's memo (qa/version_memo.py) is keyed by the choice the address asks, read and written again (lane_filter.parse, encode),
    never by the address's own text: text that names no choice, or the same choice another way, makes no entry of its own, and where no
    filter is drawn (the switch off, the bubble's window) the parameter is no part of the key."""
    def polled(self, query):
        answer = self.client.get("/view/version" + query, HOST)
        self.assertEqual(answer.status, 200, answer.text[:300])
        return json.loads(answer.text)["version"]

    def shares_one_entry(self, plain_query, queries):
        memo = self.app.version_memo
        plain = self.polled(plain_query)
        size, used = memo.size("alpha"), memo.used
        for query in queries:
            self.assertEqual(self.polled(query), plain, query[:60])
        self.assertEqual(memo.size("alpha"), size)
        self.assertEqual(memo.used, used + len(queries))          # each was answered by the entry the plain poll made

    def test_text_that_names_no_choice_is_the_plain_polls_entry(self):
        self.on()
        self.shares_one_entry("", ["?tags=garbage%d" % n for n in range(version_memo.PER_PROJECT + 3)]
                              + ["?tags=done:fdr_qa_%d" % n for n in range(3)] + ["?tags=in_review:" + "x" * lane_filter.MAX_ASKED, "?tags=;;,:"])

    def test_one_choice_is_one_entry_however_the_address_spells_it(self):
        self.on()
        self.shares_one_entry("?tags=in_review:fdr_qa_1,fdr_qa_2",
                              ["?tags=in_review:fdr_qa_2,fdr_qa_1", "?tags=in_review:fdr_qa_2;nonsense;in_review:fdr_qa_1,,;done:x",
                               "?tags=in_review:%2566dr_qa_1,fdr_qa_2", "?tags=in_review%3Afdr_qa_1%2Cfdr_qa_2"])
        self.assertNotEqual(self.polled("?tags=in_review:fdr_qa_1"), self.polled("?tags=in_review:fdr_qa_1,fdr_qa_2"))

    def test_where_no_filter_is_drawn_the_parameter_is_no_part_of_the_key(self):
        asked = ["tags=in_review:fdr_qa_%d" % n for n in range(1, 6)]
        self.shares_one_entry("", ["?" + one for one in asked])                         # the switch off
        self.on()
        self.shares_one_entry("?frame=1", ["?frame=1&" + one for one in asked])         # the bubble's window


class EscapedTest(Case):
    def test_a_tag_from_the_board_is_drawn_escaped_and_goes_through_the_address(self):
        odd = {"id": "label-odd", "name": '<b>"x",y;z:~&amp'}
        self.board.open_rows[4] = tl.open_row(42, "in_review", "a-ref", (odd,))
        self.refresh()
        self.on()
        board = self.drawn("/?tab=p-p1")
        found = [one for one in buttons(lane_of(board, "In Review")) if one[0] != "fdr_qa_1" and one[0] != "fdr_qa_2"]
        self.assertEqual(len(found), 1)
        words, count, pressed, value = found[0]
        self.assertEqual(words, str(escape(odd["name"])))
        self.assertNotIn("<b>", board)
        asked = lane_filter.parse(value.replace("&amp;", "&"))
        self.assertEqual(asked, {"in_review": frozenset({odd["name"]})})
        # Its own address (what the form sends, quoted as a browser quotes it) narrows the lane to that card.
        from urllib.parse import quote
        narrowed = self.drawn("/?tab=p-p1&tags=" + quote(lane_filter.encode(asked), safe=""))
        self.assertEqual((hidden(narrowed, "ACM-1"), hidden(narrowed, "ACM-42")), (True, False))
        self.assertIn("&amp;tags=in_review:", self.page(path="/?tab=p-p1&tags=" + quote(lane_filter.encode(asked), safe="")))


class EachStateTest(Case):
    def test_the_page_off_then_on(self):
        def check(on):
            board = self.drawn("/?tab=p-p1&tags=" + ONE)
            self.assertEqual("qa-lane-tag" in board, on)
            self.assertEqual(hidden(board, "ACM-2"), on)
        switch_help.each_state(self, self.project(), lane_filter.SWITCH, check)
