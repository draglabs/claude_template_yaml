import re
import unittest

import helpers
from qa import settings_rules as rules, settings_try
from qa.answer import Answer
from qa.board import Identity
from qa.fakes.services import FakeServices

BOARD_OK = ("The new board key was not kept: the board did not answer. Nothing was changed.",
            "The new board key was not kept: the board answered, but refused the key or does not know this project's company. Nothing was changed.")
GIT_OK = ("The new git token for app was not kept: the git host did not answer. Nothing was changed.",
          "The new git token for app was not kept: the git host answered, but the token cannot read that repo. Nothing was changed.")
REASONS = ("more than one company", "does not reach this project's company", "instance admin")


class TrySentencesCase(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.add_project("alpha", users={})
        self.project = self.load_registry()._projects["alpha"]
        self.fake = FakeServices(helpers.Clock())
        self.board, self.git = self.fake.board("alpha"), self.fake.githost("alpha")

    def run_try(self, kind):
        return settings_try.run([rules.Try(kind, "app")], self.project, self.fake.services)

    def assertPlain(self, sentence):
        self.assertTrue(sentence.endswith("Nothing was changed."), sentence)
        self.assertNotRegex(sentence, r"\d")          # no status code, no timing
        for word in ("HTTP", "Error", "Exception", "timed", "TLS", "JSON", "seconds"):
            self.assertNotIn(word, sentence)


class BoardKeyTryTest(TrySentencesCase):
    def test_every_failure_of_the_key_try_is_one_of_two_sentences_or_a_plain_reason(self):
        failures = [Answer(problem="asking the board whose key this is could not be done: the board did not answer within 5 seconds"),
                    Answer(problem="x: the board could not be reached (tls)"),
                    Answer(problem="x: the board answered HTTP 502", status=502),
                    Answer(problem="x: the board answered HTTP 500", status=500),
                    Answer(problem="x: the board's answer was not JSON"),
                    Answer(problem="x: its answer did not say which companies the key reaches"),
                    Answer(problem="x: the board refused this project's key (HTTP 401)", status=401),
                    Answer(problem="x: the board refused this project's key (HTTP 403)", status=403),
                    Answer(problem="x: the board has no such thing (HTTP 404)", status=404)]
        seen = set()
        for answer in failures:
            self.board.identity = answer
            sentence = self.run_try("board")
            self.assertIn(sentence, BOARD_OK, answer)
            self.assertPlain(sentence)
            seen.add(sentence)
        self.assertEqual(seen, set(BOARD_OK))

    def test_a_status_code_picks_the_kind_and_a_refused_key_is_never_called_unanswered(self):
        self.board.identity = Answer(problem="refused (HTTP 401)", status=401)
        self.assertEqual(self.run_try("board"), BOARD_OK[1])
        self.board.identity = Answer(problem="gateway (HTTP 504)", status=504)
        self.assertEqual(self.run_try("board"), BOARD_OK[0])

    def test_a_key_that_answers_but_is_not_this_companys_gives_the_plain_reason(self):
        for identity in (Identity(("acme", "other"), False), Identity(("other",), False), Identity(("acme",), True)):
            self.board.identity = Answer(value=identity)
            sentence = self.run_try("board")
            self.assertTrue(any(reason in sentence for reason in REASONS), sentence)
            self.assertPlain(sentence)


class GitTokenTryTest(TrySentencesCase):
    def test_every_failure_of_the_token_try_is_one_of_two_sentences(self):
        failures = [Answer(problem="reading the project of app: the git host did not answer in time"),
                    Answer(problem="reading the project of app: the git host could not be reached (tls)"),
                    Answer(problem="x: the git host answered HTTP 502", status=502),
                    Answer(problem="x: the git host answered HTTP 500", status=500),
                    Answer(problem="x: the git host's answer was not JSON"),
                    Answer(problem="x: the git host's answer was not a project"),
                    Answer(problem="x: it was not asked: it needs a registered repo with a token"),
                    Answer(problem="x: the git host refused the token (HTTP 401)", status=401),
                    Answer(problem="x: the git host refused the token (HTTP 403)", status=403),
                    Answer(problem="x: there is no such project (HTTP 404)", status=404),
                    Answer(problem="x: the git host answered with another project than the one registered", status=200)]
        seen = set()
        for answer in failures:
            self.git.reads["app"] = answer
            sentence = self.run_try("git")
            self.assertIn(sentence, GIT_OK, answer)
            self.assertPlain(sentence.replace("git token for app", "git token for the app"))
            seen.add(sentence)
        self.assertEqual(seen, set(GIT_OK))

    def test_a_token_that_reads_its_repo_passes(self):
        self.git.reads["app"] = Answer(value=True)
        self.assertEqual(self.run_try("git"), "")


if __name__ == "__main__":
    unittest.main()


class UnreadableAnswerTest(TrySentencesCase):
    def test_an_answer_that_could_not_be_read_is_the_board_not_answering_word_for_word_as_main_says_it(self):
        """W-H4 retry 2 (R5): a 2xx the board gave that could not be used is, to the person trying a key, the board not
        answering usefully: the first of the two sentences, byte for byte, never a third."""
        for cause in ("answer empty", "answer not JSON", "answer too large", "answer of the wrong kind"):
            self.board.identity = Answer(problem="x: the board's answer was not JSON", http=200, cause=cause)
            sentence = self.run_try("board")
            self.assertEqual(sentence, "The new board key was not kept: the board did not answer. Nothing was changed.", cause)
            self.assertIn(sentence, BOARD_OK)
            self.assertPlain(sentence)
