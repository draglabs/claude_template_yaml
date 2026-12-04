"""W-H4: the server has eight threads and at most two sign-in hashes run at once; the rest wait briefly and are told to try again."""
import re
import threading
import unittest
from unittest import mock

import helpers
from qa import signin
from qa.wsgi import App
from qa.fakes.services import FakeServices

HOST = "qa.alpha.example.test"
PW = "alpha password one"
BUSY = "Sign-in is busy just now. Wait a moment and try again. This was not counted as a wrong try."


class SlotsTest(helpers.Workspace):
    def setUp(self):
        super().setUp()
        self.add_project("alpha", users={"alice": helpers.hash_for(PW)})
        clock = helpers.Clock()
        self.client = helpers.Client(App(self.load_registry(), clock, FakeServices(clock).services))
        self.taken = []
        self.addCleanup(self.release)

    def release(self):
        while self.taken:
            signin.HASH_SLOTS.release()
            self.taken.pop()

    def fill(self):
        for _ in range(signin.HASH_AT_ONCE):
            signin.HASH_SLOTS.acquire()
            self.taken.append(1)

    def attempt(self, name, password):
        page = self.client.get("/signin", HOST)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        return self.client.post("/signin", HOST, {"username": name, "password": password, "csrf_token": token})

    def test_the_server_is_given_eight_threads_and_two_hashes(self):
        from qa import cli
        with mock.patch("waitress.serve") as serve:
            cli._serve(object(), "127.0.0.1", 3077)
        self.assertEqual(serve.call_args.kwargs["threads"], 8)
        self.assertEqual(signin.HASH_AT_ONCE, 2)

    def test_with_both_slots_taken_a_sign_in_waits_briefly_and_is_told_to_try_again_in_the_same_words_whoever_it_names(self):
        self.fill()
        with mock.patch.object(signin, "HASH_WAIT_S", 0.05):
            known = self.attempt("alice", PW)
            unknown = self.attempt("nobody", "whatever password")
            invalid = self.attempt("not a name!", "whatever password")
        for response in (known, unknown, invalid):
            self.assertEqual(response.status, 503)
            self.assertIn(BUSY, response.text)
        self.assertEqual(signin.HASH_WAIT_S, 5)

    def test_a_busy_answer_is_not_a_wrong_try_so_the_name_is_never_locked_by_it(self):
        self.fill()
        with mock.patch.object(signin, "HASH_WAIT_S", 0.01):
            for _ in range(12):
                self.attempt("alice", "wrong wrong wrong")
        self.release()
        self.assertEqual(self.attempt("alice", PW).status, 303)

    def test_a_sign_in_that_waits_gets_its_turn_when_a_slot_frees_inside_the_wait(self):
        self.fill()
        threading.Timer(0.1, lambda: (signin.HASH_SLOTS.release(), self.taken.pop())).start()
        with mock.patch.object(signin, "HASH_WAIT_S", 3):
            self.assertEqual(self.attempt("alice", PW).status, 303)

    def test_adding_a_user_is_not_bounded_by_the_slots(self):
        self.fill()
        self.assertTrue(signin.hash_password("some long password", b"s" * 16, **helpers.FAST).startswith("scrypt$"))


if __name__ == "__main__":
    unittest.main()
