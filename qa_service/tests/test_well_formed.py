"""W-H14: text from every outside source is made well-formed where it enters, by one function (qa/wellformed.py).

Each source is fed a lone high surrogate, a lone low surrogate and a body nested deeper than the walk goes (json.loads reads it), and
answers with a drawn page or a 4xx in words, never a 500. An identifier used to build an address that the cleaning or trimming would
change, or that is empty, not text, `.` or `..`, is not used: its row is dropped. Every value is made up; nothing opens a connection."""
import dataclasses
import json
import re
import unittest

import helpers
import test_board_malformed as bm
import test_view_pulls as vp
from chat_case import ChatCase
from qa import appsite, harness, wellformed
from qa.answer import Deadline
from qa.appsite_http import HttpAppSite
from qa.board_http import HttpBoard
from qa.fakes.services import FakeServices
from qa.fakes.transport import FakeTransport
from qa.githost_http import HttpGitHost
from qa.registry import Repo
from qa.transport import Reply
from qa.webhook import Ask
from qa.webhook_http import HttpWebhook
from qa.wsgi import App
from test_api_harness import HarnessCase, run
from test_api_status import PLUGIN_REPOS, TOKEN_A
from test_appsite import REPOS, SHA, dev, live

HIGH, LOW, FFFD = "\ud800", "\udc00", "�"
SMILE = "\U0001F600"
ALPHA_HOST, PW = "qa.alpha.example.test", "alpha password one"
DEPTH = 3000          # json.loads reads this deep; a walk of the decoded value does not


def deep(depth=DEPTH):
    return "[" * depth + "]" * depth


def body_with(value, extra=None):
    """`value` as JSON, with `extra` (raw JSON text) as a field "extra" of it, or of each of its rows."""
    text = json.dumps(value)
    if extra is None:
        return text
    if isinstance(value, list):
        return "[" + ", ".join(json.dumps(one)[:-1] + ', "extra": ' + extra + "}" for one in value) + "]"
    return text[:-1] + ', "extra": ' + extra + "}"


def encodable(value):
    """Whether every text in `value` (dataclasses, tuples and all) encodes as UTF-8; raises when one does not."""
    json.dumps(value, ensure_ascii=False, default=lambda one: dataclasses.asdict(one) if dataclasses.is_dataclass(one) else str(one)).encode("utf-8")
    return True


class DeepTest(unittest.TestCase):
    def test_the_deep_body_is_read_by_json_loads_and_not_by_the_walk(self):
        decoded = json.loads(deep())
        with self.assertRaises(RecursionError):
            wellformed.well_formed(decoded)


class RuleTest(unittest.TestCase):
    def test_lone_halves_become_the_replacement_character_and_a_pair_split_in_two_strings_is_whole_again(self):
        self.assertEqual(wellformed.text("a" + HIGH + "b" + LOW), "a" + FFFD + "b" + FFFD)
        self.assertEqual(wellformed.text("\ud83d" + "\ude00"), SMILE)
        self.assertEqual(wellformed.text(LOW + HIGH), FFFD + FFFD)
        self.assertEqual(wellformed.text("plain \x07 " + SMILE), "plain \x07 " + SMILE)
        self.assertEqual(wellformed.well_formed({HIGH: [LOW, 1, None]}), {FFFD: [FFFD, 1, None]})

    def test_where_the_cleaning_changes_a_value_is_named(self):
        self.assertIsNone(wellformed.changed_at({"a": ["b", 1]}))
        self.assertEqual(wellformed.changed_at({"suites": [{"title": "x"}, {"cases": [{"title": "t" + LOW}]}]}), "suites[1].cases[0].title")
        self.assertEqual(wellformed.changed_at({"a": {HIGH: 1}}), "a." + FFFD)

    def test_an_identifier_is_usable_only_as_sent(self):
        for good in ("id-1", "ACM-1", "w-1/the-work", "a.b", "..x"):
            self.assertTrue(wellformed.usable_id(good), good)
        for bad in ("", " ", " id-1", "id-1 ", "\tid-1", ".", "..", "id" + HIGH, "id" + LOW, "id\x01", 9, None, ["id"]):
            self.assertFalse(wellformed.usable_id(bad), repr(bad))


# --- the board ---

class BoardTest(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.board = HttpBoard(bm.API, "acme", bm.KEY, self.transport, Deadline(10, helpers.Clock()), 5, [bm.KEY])

    def test_a_ticket_id_or_identifier_with_outer_whitespace_or_a_dot_name_is_dropped_and_the_rest_kept(self):
        path = "companies/acme/issues?labelId=l1"
        for bad in ({"id": " id-9 "}, {"id": "id-9 "}, {"id": "."}, {"id": ".."}, {"identifier": " ACM-9"}, {"identifier": ".."}):
            self.transport.replies[bm.API + path] = bm.ok([bm.GOOD, dict(dict(bm.GOOD, id="id-9", identifier="ACM-9"), **bad)])
            got = self.board.issues_with_label("l1")
            self.assertEqual(([one["id"] for one in got.value], len(got.dropped)), (["id-1"], 1), bad)
            self.transport.replies[bm.API + "issues/id-9"] = bm.ok(dict(dict(bm.GOOD, id="id-9"), **bad))
            self.assertFalse(self.board.issue("id-9").ok, bad)

    def test_a_lone_half_anywhere_is_cleaned_and_a_deep_answer_refused_as_not_json(self):
        for half in (HIGH, LOW):
            self.transport.replies[bm.API + "issues/id-1"] = bm.ok(dict(bm.GOOD, title="T" + half))
            self.assertEqual(self.board.issue("id-1").value["title"], "T" + FFFD)
        self.transport.replies[bm.API + "issues/id-1"] = Reply(200, body_with(bm.GOOD, deep()))
        self.assertEqual(self.board.issue("id-1").problem, "reading the ticket could not be done: the board's answer was not JSON")


# --- the git host ---

GIT = "https://git.example.test/api/v4/projects/acme%2Fapp/"
PULLS = GIT + "merge_requests?state=all&order_by=updated_at&sort=desc&per_page=100&page=1"


def merge_request(number, branch, title="A change", state="opened"):
    return {"iid": number, "state": state, "source_branch": branch, "title": title,
            "web_url": "https://git.example.test/acme/app/-/merge_requests/%s" % number}


class Everywhere(FakeTransport):
    """Answers every GET and POST with one reply."""

    def __init__(self, reply):
        super().__init__()
        self.reply = reply

    def get(self, url, headers, timeout):
        self.calls.append((url, dict(headers), timeout))
        return self.reply

    def _write(self, method, url, headers, body, timeout):
        self.writes.append((method, url, dict(headers), body, timeout))
        return self.reply


def git_host(transport):
    return HttpGitHost("https://git.example.test/api/v4", [Repo("app", "acme/app", "App")], {"app": helpers.SECRET_VALUES["repo_token"]},
                       transport, Deadline(30, helpers.Clock()), 5, [])


class GitHostTest(unittest.TestCase):
    def reads(self, host):
        """Every read of the git host, and the one write, each called once."""
        return {"commits_ahead": lambda: host.commits_ahead("app", SHA, "f" * 40), "reads_repo": lambda: host.reads_repo("app"),
                "branch_head": lambda: host.branch_head("app", "main"), "on_branch": lambda: host.on_branch("app", SHA, "main"),
                "tags": lambda: host.tags("app"), "tag": lambda: host.tag("app", "v1"), "pipelines": lambda: host.pipelines("app", "v1"),
                "pull_requests": lambda: host.pull_requests("app"),
                "create_tag": lambda: host.create_tag("app", "v1", SHA, "the release", "fake-release-token-x")}

    def test_a_pull_request_with_a_lone_half_in_its_title_is_kept_cleaned(self):
        for half in (HIGH, LOW):
            transport = FakeTransport()
            transport.replies[PULLS] = bm.ok([merge_request(7, "ACM-1-x", title="Make " + half)])
            [one] = git_host(transport).pull_requests("app").value
            self.assertEqual(one.title, "Make " + FFFD)

    def test_a_pull_request_whose_number_or_branch_cannot_build_an_address_is_dropped_and_the_rest_kept(self):
        bad = [merge_request(8, "ACM-1-x" + HIGH), merge_request(9, LOW), merge_request(10, " ACM-1-y"), merge_request(11, "."),
               merge_request(12, ".."), merge_request(13, ""), merge_request("14", "ACM-1-z"), merge_request(True, "ACM-1-z"),
               merge_request(-3, "ACM-1-z"), dict(merge_request(15, "ACM-1-z"), source_branch=None)]
        transport = FakeTransport()
        transport.replies[PULLS] = bm.ok([merge_request(7, "ACM-1-a")] + bad + [merge_request(0, "ACM-1-b")])
        got = git_host(transport).pull_requests("app")
        self.assertEqual([one.number for one in got.value], [7, 0])

    def test_dropped_rows_still_count_toward_a_full_page(self):
        transport = FakeTransport()
        transport.replies[PULLS] = bm.ok([merge_request(n, "ACM-1-%d" % n) for n in range(1, 100)] + [merge_request(100, " x")])
        transport.replies[PULLS[:-1] + "2"] = bm.ok([merge_request(101, "ACM-1-z")])
        self.assertEqual(len(git_host(transport).pull_requests("app").value), 100)

    def test_every_read_with_a_lone_half_anywhere_answers_well_formed_or_in_words(self):
        for half in (HIGH, LOW):
            for answer in ({"commits": [], "id": half, half: half, "path_with_namespace": "acme/app" + half, "message": half},
                           [{"name": "v1" + half, "commit": {"id": SHA}, "id": 1, "sha": SHA, "status": half}]):
                for name, read in self.reads(git_host(Everywhere(bm.ok(answer)))).items():
                    got = read()
                    self.assertTrue(encodable(got.value) if got.ok else encodable(got.problem), (name, half))

    def test_a_refused_tag_whose_words_hold_a_lone_half_is_said_cleaned(self):
        for half in (HIGH, LOW):
            got = git_host(Everywhere(Reply(400, json.dumps({"message": "no " + half})))).create_tag("app", "v1", SHA, "m", "fake-release-token-x")
            self.assertIn("no " + FFFD, got.problem)

    def test_every_read_of_a_deep_answer_is_refused_in_words(self):
        for answer in ({"commits": [], "id": 1, "path_with_namespace": "acme/app"},
                       [merge_request(7, "ACM-1-a") | {"name": "main", "commit": {"id": SHA}, "id": 1, "sha": SHA, "status": "ok"}]):
            for name, read in self.reads(git_host(Everywhere(Reply(200, body_with(answer, deep()))))).items():
                got = read()
                self.assertFalse(got.ok, name)
                self.assertTrue(encodable(got.problem), name)


class GitHostPageTest(vp.PullsCase):
    def setUp(self):
        super().setUp()
        self.transport = FakeTransport()
        services = dataclasses.replace(self.fake.services, githost_for=lambda project, deadline: HttpGitHost(
            project.registration.git_api_url, project.registration.repos, project.secrets.repo_tokens, self.transport, deadline, 5,
            project.secrets.all_values()))
        self.client.app = App(self.load_registry(), self.clock, services)

    def served(self, *rows):
        self.page()
        self.transport.replies[PULLS] = Reply(200, rows[0]) if len(rows) == 1 and isinstance(rows[0], str) else bm.ok(list(rows))
        self.page()
        self.fake.run_behind()

    def test_a_pull_request_with_a_lone_half_in_its_title_and_branch_draws_the_waiting_page_on_every_open(self):
        for half in (HIGH, LOW):
            self.served(merge_request(7, "ACM-1-first", title="Make " + half), merge_request(8, "ACM-1-" + half, title=half))
            for _ in range(3):
                text = self.page()
                self.assertIn("Make " + FFFD, text)
                self.assertIn(vp.DIFF % 7, text)
                self.assertNotIn(vp.DIFF % 8, text)          # its branch cannot be used: the row is dropped, its link missing

    def test_a_list_kept_before_the_cleaning_with_a_lone_half_is_not_shown_and_is_read_again(self):
        self.served(merge_request(7, "ACM-1-first"))
        for half in (HIGH, LOW):
            kept = json.dumps([dataclasses.asdict(vp.pr(7, "ACM-1-first", title="Make " + half))])     # as a version before W-H14 kept it: the half escaped
            self.registry_project().store.keep_pulls("app", self.clock.now, kept, "")
            self.assertNotIn(vp.DIFF % 7, self.page())           # drawn (page() checks the 200), without the list that cannot be drawn
            self.fake.run_behind()                               # the open asked for the read a fresh list would not get
            self.assertIn(vp.DIFF % 7, self.page())

    def test_a_deep_answer_draws_the_waiting_page(self):
        self.served(body_with([merge_request(7, "ACM-1-first")], deep()))
        self.page()
        self.assertNotIn(vp.DIFF % 7, self.page())

    def test_dot_names_and_outer_whitespace_in_a_branch_are_dropped(self):
        self.served(merge_request(7, "ACM-1-first"), merge_request(8, " ACM-1-x"), merge_request(9, "."), merge_request(10, ".."))
        self.assertEqual([one[0] for one in self.links(self.page())], [vp.DIFF % 7])


# --- an app's status, asked and posted ---

class StatusParseTest(unittest.TestCase):
    def test_a_lone_half_in_the_version_or_a_flag_is_cleaned_and_a_deep_body_refused(self):
        for half in (HIGH, LOW):
            got = appsite.parse_status(json.dumps(live(version="v1" + half)), "app", "production", secrets=())
            self.assertEqual(got.value.version, "v1" + FFFD)
            got = appsite.parse_status(json.dumps(dev(flags=[{"name": "f" + half, "ticket": half, "added": "2026-11-20"}])), "app", "dev", secrets=())
            self.assertEqual((got.value.flags[0].name, got.value.flags[0].ticket), ("f" + FFFD, FFFD))
            got = appsite.parse_status(json.dumps(dev(app="ap" + half)), "app", "dev", secrets=())
            self.assertTrue(encodable(got.problem))
        self.assertEqual(appsite.parse_status(body_with(dev(), deep()), "app", "dev", secrets=()).problem, "its answer was not JSON")

    def test_the_asked_status_is_read_cleaned(self):
        transport = FakeTransport()
        transport.replies[REPOS[0].prod_status_url] = bm.ok(live(version="v1" + HIGH))
        site = HttpAppSite(REPOS, helpers.SECRET_VALUES["app_token"], transport, Deadline(10, helpers.Clock()), 5, [])
        self.assertEqual(site.status("app", "production").value.version, "v1" + FFFD)


class StatusPageTest(helpers.Workspace):
    PAGES = ("/", "/status", "/harness/", "/?tab=p-p1", "/view/board", "/settings")

    def setUp(self):
        super().setUp()
        self.add_project("alpha", users={"alice": helpers.hash_for(PW)}, repos=PLUGIN_REPOS, secret_changes={"harness_token": TOKEN_A})
        self.clock = helpers.Clock()
        self.fake = FakeServices(self.clock)
        self.transport = FakeTransport()
        services = dataclasses.replace(self.fake.services, appsite_for=lambda project, deadline: HttpAppSite(
            project.registration.repos, project.secrets.app_token, self.transport, deadline, 5, project.secrets.all_values()))
        self.client = helpers.Client(App(self.load_registry(), self.clock, services))
        page = self.client.get("/signin", ALPHA_HOST)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        self.client.post("/signin", ALPHA_HOST, {"username": "alice", "password": PW, "csrf_token": token})

    def post(self, body):
        return self.client.request("POST", "/api/status", ALPHA_HOST, headers={"Authorization": "Bearer " + TOKEN_A}, origin=None,
                                   raw=json.dumps(body).encode())

    def test_a_posted_and_an_answered_status_with_lone_halves_draw_every_page(self):
        for half in (HIGH, LOW):
            flags = [{"name": "f" + half, "ticket": "ACM-1" + half, "added": "2026-11-20"}]
            self.assertEqual(self.post(dev(app="plugin", flags=flags)).status, 200)
            self.assertEqual(self.post(live(app="plugin", version="v1" + half)).status, 200)
            self.transport.replies["https://dev.example.test/s"] = bm.ok(dev(flags=flags))
            for _ in range(2):
                for path in self.PAGES:
                    self.assertLess(self.client.get(path, ALPHA_HOST).status, 500, (path, half))
                self.fake.run_behind()
            self.assertIn("v1" + FFFD, self.client.get("/status", ALPHA_HOST).text)
            self.assertIn("f" + FFFD, self.client.get("/", ALPHA_HOST).text)

    def test_a_status_kept_before_the_cleaning_with_a_lone_half_draws_every_page(self):
        flags = [{"name": "f" + HIGH, "ticket": "ACM-1", "added": "2026-11-20"}]
        kept = json.dumps(dev(app="plugin", flags=flags))            # as a version before W-H14 kept a post: the half escaped
        self.client.app.registry.by_host(ALPHA_HOST).store.keep_posted("plugin", "dev", self.clock.now, kept)
        for path in self.PAGES:
            self.assertLess(self.client.get(path, ALPHA_HOST).status, 500, path)


# --- a harness post ---

class HarnessTest(HarnessCase):
    def refused(self, body, field):
        response = self.post(body) if not isinstance(body, str) else self.post(body.encode())
        self.assertEqual(response.status, 400, response.body)
        self.assertIn(field, json.loads(response.body)["error"])
        self.assertEqual(self.kept(), [])

    def test_a_lone_half_anywhere_in_a_post_is_refused_naming_the_field_and_nothing_is_kept(self):
        for half in (HIGH, LOW):
            data = run()
            data["suites"][0]["cases"][1]["title"] = "A locked " + half
            self.refused(data, "suites[0].cases[1].title")
            data = run()
            data["suites"][0]["cases"][2]["reason"] = half
            self.refused(data, "suites[0].cases[2].reason")
            data = run()
            data["suites"][0]["title"] = half
            self.refused(data, "suites[0].title")
            self.refused(run(app="app" + half), "app")
            self.refused(run(note={"k" + half: 1}), "note.k" + FFFD)
        self.assertEqual(self.post(run()).status, 200)
        self.assertEqual(len(self.kept()), 1)

    def test_the_sentence_never_repeats_the_bad_text(self):
        data = run()
        data["suites"][0]["title"] = "SECRET-WORDS " + HIGH
        error = json.loads(self.post(data).body)["error"]
        self.assertNotIn("SECRET-WORDS", error)
        self.assertEqual(error, "The run was refused: the text at suites[0].title is not well-formed: it holds half of a character (a lone surrogate).")

    def test_a_deep_field_the_format_ignores_is_refused_as_not_json(self):
        response = self.post(body_with(run(), deep()).encode())
        self.assertEqual((response.status, json.loads(response.body)["error"]), (400, "The run was refused: the body was not JSON."))
        self.assertEqual(self.kept(), [])

    def test_the_parser_refuses_and_names_the_field(self):
        data = run()
        data["suites"][0]["cases"][0]["title"] = HIGH
        self.assertIn("suites[0].cases[0].title", harness.parse_run(json.dumps(data), ["app"], helpers.Clock().now).problem)


# --- the webhook's answer: never read ---

class WebhookTest(unittest.TestCase):
    def test_whatever_the_webhook_answers_is_not_read_and_a_2xx_is_asked(self):
        for body in (json.dumps({"words": HIGH}), json.dumps({"words": LOW}), deep()):
            hook = HttpWebhook("https://hook.example.test/run", "fake-harness-hook-secret-31", Everywhere(Reply(200, body)), 5, [])
            self.assertTrue(hook.ask(Ask("alpha", "app", SHA, "alice", "2026-12-03T07:00:00Z"), 1_800_000_000.0).ok)
            hook = HttpWebhook("https://hook.example.test/run", "fake-harness-hook-secret-31", Everywhere(Reply(500, body)), 5, [])
            self.assertEqual(hook.ask(Ask("alpha", "app", SHA, "alice", "2026-12-03T07:00:00Z"), 1_800_000_000.0).problem,
                             "The harness webhook answered HTTP 500.")


# --- the chat model's answer ---

class ChatTest(ChatCase):
    def setUp(self):
        super().setUp()
        self.ready()

    def streamed(self, *chunks):
        self.model.chunks = list(chunks)
        status, lines, raw, _ = self.ask("hello")
        self.assertEqual(status, 200)
        for one in lines:
            self.assertTrue(encodable(one), one)
        return "".join(one["v"] for one in lines if one["t"] == "text"), lines[-1]

    def test_a_pair_split_across_two_pieces_comes_through_whole_in_the_stream_and_the_answer(self):
        text, last = self.streamed("a\ud83d", "\ude00b")
        self.assertEqual(text, "a" + SMILE + "b")
        self.assertEqual(last["t"], "done")
        self.assertIn("a" + SMILE + "b", last["html"])

    def test_a_lone_high_half_at_the_end_and_a_lone_low_half_at_the_start_become_the_replacement_character(self):
        text, last = self.streamed(LOW + "start", "middle " + HIGH + " x", "end" + HIGH)
        self.assertEqual(text, FFFD + "startmiddle " + FFFD + " xend")
        self.assertIn(FFFD + "startmiddle " + FFFD + " xend" + FFFD, last["html"])

    def test_a_lone_half_in_the_persons_own_message_reaches_the_model_cleaned(self):
        # The page sends the conversation as JSON, whose escapes can carry a half (a pasted text cut inside an emoji).
        for half in (HIGH, LOW):
            self.model.chunks = ["fine"]
            status, lines, _, _ = self.ask("what is " + half + " this", "an earlier answer " + half, "and this?")
            self.assertEqual((status, lines[-1]["t"]), (200, "done"))
            self.assertEqual([one["content"] for one in self.model.requests[-1].messages],
                             ["what is " + FFFD + " this", "an earlier answer " + FFFD, "and this?"])

    def test_a_piece_that_is_only_a_high_half_waits_for_the_next(self):
        text, last = self.streamed("\ud83d", "\ude00", "!")
        self.assertEqual(text, SMILE + "!")


if __name__ == "__main__":
    unittest.main()
