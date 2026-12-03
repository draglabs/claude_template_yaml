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
        self.assertTrue(stored.startswith("scrypt$131072$8$1$"), stored)

    def test_verification_reads_the_parameters_from_the_stored_string(self):
        stored = signin.hash_password("pw pw pw pw pw pw", b"c" * 16, n=32, r=8, p=1)
        self.assertTrue(stored.startswith("scrypt$32$8$1$"))
        self.assertTrue(signin.verify_password(stored, "pw pw pw pw pw pw"))

    def test_a_malformed_hash_is_an_error_to_parse(self):
        for bad in ("", "plain", "scrypt$1$2", "bcrypt$16$8$1$AAAA$AAAA", "scrypt$x$8$1$AAAA$AAAA"):
            with self.assertRaises(ValueError):
                signin.parse_hash(bad, 2)

    def test_a_new_hash_uses_a_fresh_salt(self):
        self.assertNotEqual(signin.new_salt(), signin.new_salt())
        self.assertEqual(len(signin.new_salt()), 16)


class StrengthTest(unittest.TestCase):
    def test_a_stored_hash_below_the_floor_is_refused_without_quoting_it(self):
        stored = helpers.hash_for("pw pw pw pw pw pw")
        with self.assertRaises(ValueError) as caught:
            signin.parse_hash(stored, min_n=signin.MIN_SCRYPT_N)
        self.assertNotIn(stored.split("$")[5], str(caught.exception))
        signin.parse_hash(stored, min_n=16)

    def test_the_floor_is_no_higher_than_the_default(self):
        self.assertLessEqual(signin.MIN_SCRYPT_N, signin.SCRYPT_N)

    def test_absurd_parameters_are_refused(self):
        for n, r, p in ((2 ** 30, 8, 1), (2 ** 14, 1000, 1), (2 ** 14, 8, 1000)):
            stored = "scrypt$%d$%d$%d$AAAA$AAAA" % (n, r, p)
            with self.assertRaises(ValueError):
                signin.parse_hash(stored, 2)


class FingerprintTest(unittest.TestCase):
    def test_a_fingerprint_follows_the_hash_and_does_not_contain_it(self):
        a, b = helpers.hash_for("pw pw pw pw pw pw"), helpers.hash_for("pw pw pw pw pw pw", b"another salt!!!!")
        self.assertEqual(signin.fingerprint(a), signin.fingerprint(a))
        self.assertNotEqual(signin.fingerprint(a), signin.fingerprint(b))
        self.assertNotIn(a.split("$")[5], signin.fingerprint(a))


class FormTokenTest(unittest.TestCase):
    key = b"k" * 32

    def test_a_token_is_good_for_its_host_and_cookie_until_it_expires(self):
        cookie, token = signin.issue_form_token(self.key, "qa.a.test", 1000.0, "nonce1")
        self.assertEqual(signin.form_token_for(self.key, "qa.a.test", cookie, 1000.0 + 60), token)
        self.assertNotEqual(signin.form_token_for(self.key, "qa.b.test", cookie, 1000.0 + 60), token)
        self.assertIsNone(signin.form_token_for(self.key, "qa.a.test", cookie, 1000.0 + signin.SIGNIN_FORM_SECONDS))
        self.assertNotEqual(signin.form_token_for(b"j" * 32, "qa.a.test", cookie, 1000.0 + 60), token)

    def test_a_missing_or_mangled_cookie_has_no_token(self):
        for bad in (None, "", "x", "abc.def", "1.", ".x", "99999999999.n"):
            self.assertIsNone(signin.form_token_for(self.key, "h", bad, 1000.0), bad)

    def test_two_cookies_give_two_tokens(self):
        a = signin.issue_form_token(self.key, "h", 1000.0, "n1")[1]
        b = signin.issue_form_token(self.key, "h", 1000.0, "n2")[1]
        self.assertNotEqual(a, b)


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


class VerifyNothingTest(unittest.TestCase):
    def test_it_runs_with_and_without_a_real_hash_to_match(self):
        signin.verify_nothing("whatever", helpers.hash_for("pw pw pw pw pw pw"))
        signin.verify_nothing("whatever", None)


    def test_the_floor_is_a_required_argument(self):
        with self.assertRaises(TypeError):
            signin.parse_hash(helpers.hash_for("pw pw pw pw pw pw"))

    def test_the_dearest_hash_is_the_one_an_unknown_name_is_charged(self):
        cheap = signin.hash_password("pw pw pw pw pw pw", b"a" * 16, n=16, r=8, p=1)
        dear = signin.hash_password("pw pw pw pw pw pw", b"b" * 16, n=64, r=8, p=1)
        self.assertEqual(signin.costliest([cheap, dear, cheap]), dear)
        self.assertIsNone(signin.costliest([]))


class UsernameTest(unittest.TestCase):
    def test_normalised_to_lower_case(self):
        self.assertEqual(signin.normalise_username(" Alice "), "alice")

    def test_refuses_what_is_not_a_username(self):
        for bad in ("", "a b", "x" * 65, "al/ice", "a\nb", "<b>"):
            self.assertIsNone(signin.normalise_username(bad), bad)


if __name__ == "__main__":
    unittest.main()
