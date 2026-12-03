import unittest

import helpers
from qa import signin
from qa.signin import LockState


class HashTest(unittest.TestCase):
    def test_a_right_password_verifies_and_a_wrong_one_does_not(self):
        stored = helpers.hash_for("a long enough password")
        self.assertTrue(signin.verify_password(stored, "a long enough password"))
        self.assertFalse(signin.verify_password(stored, "a long enough passwore"))

    def test_the_hash_does_not_contain_the_password(self):
        self.assertNotIn("a long enough password", helpers.hash_for("a long enough password"))

    def test_two_salts_give_two_hashes(self):
        a = signin.hash_password("same password here", b"a" * 16, **helpers.FAST)
        b = signin.hash_password("same password here", b"b" * 16, **helpers.FAST)
        self.assertNotEqual(a, b)

    def test_the_defaults_are_the_slow_ones(self):
        stored = signin.hash_password("same password here", b"a" * 16)
        self.assertTrue(stored.startswith("scrypt$16384$8$1$"), stored)

    def test_verification_reads_the_parameters_from_the_stored_string(self):
        stored = signin.hash_password("pw pw pw pw pw pw", b"c" * 16, n=32, r=8, p=1)
        self.assertTrue(stored.startswith("scrypt$32$8$1$"))
        self.assertTrue(signin.verify_password(stored, "pw pw pw pw pw pw"))

    def test_a_malformed_hash_is_an_error_to_parse(self):
        for bad in ("", "plain", "scrypt$1$2", "bcrypt$16$8$1$AAAA$AAAA", "scrypt$x$8$1$AAAA$AAAA"):
            with self.assertRaises(ValueError):
                signin.parse_hash(bad)

    def test_a_new_hash_uses_a_fresh_salt(self):
        self.assertNotEqual(signin.new_salt(), signin.new_salt())
        self.assertEqual(len(signin.new_salt()), 16)


class LockoutTest(unittest.TestCase):
    def test_five_failures_lock_for_fifteen_minutes(self):
        state = LockState(0, None, None)
        for i in range(4):
            state = signin.after_failure(state, 1000.0 + i)
            self.assertFalse(signin.is_locked(state, 1000.0 + i))
        state = signin.after_failure(state, 1004.0)
        self.assertTrue(signin.is_locked(state, 1004.0))
        self.assertTrue(signin.is_locked(state, 1004.0 + 15 * 60 - 1))
        self.assertFalse(signin.is_locked(state, 1004.0 + 15 * 60))

    def test_after_the_lock_ends_there_are_five_new_tries(self):
        state = LockState(0, None, None)
        for i in range(5):
            state = signin.after_failure(state, 1000.0)
        later = 1000.0 + 15 * 60 + 1
        self.assertFalse(signin.is_locked(state, later))
        for i in range(4):
            state = signin.after_failure(state, later)
        self.assertFalse(signin.is_locked(state, later))

    def test_old_failures_are_forgotten(self):
        state = LockState(0, None, None)
        for i in range(4):
            state = signin.after_failure(state, 1000.0)
        state = signin.after_failure(state, 1000.0 + 15 * 60 + 1)
        self.assertEqual(state.count, 1)


class UsernameTest(unittest.TestCase):
    def test_normalised_to_lower_case(self):
        self.assertEqual(signin.normalise_username(" Alice "), "alice")

    def test_refuses_what_is_not_a_username(self):
        for bad in ("", "a b", "x" * 65, "al/ice", "a\nb", "<b>"):
            self.assertIsNone(signin.normalise_username(bad), bad)


if __name__ == "__main__":
    unittest.main()
