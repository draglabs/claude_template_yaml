"""The destination rule for the harness webhook: its address and the secret it is signed with travel together."""
import helpers
from qa import settings_rules as rules
from qa.webhook import HARNESS_WEBHOOK_SECRET
from settings_case import ALPHA, GOOD, SettingsCase

FIRST, OTHER_HOST, SAME_HOST = "https://hook.example.test/run", "https://other-hook.example.test/run", "https://hook.example.test/another"
TYPED = "fake-typed-hook-secret-55"


class WebhookSettingsTest(SettingsCase):
    def setUp(self):
        super().setUp()
        self.sign_in()
        self.assertEqual(self.act("harness-webhook", {"harness_webhook": FIRST}).status, 200)
        self.assertEqual(self.act("secret", {"kind": "webhook_secret", "subject": HARNESS_WEBHOOK_SECRET, "value": GOOD}).status, 200)

    def webhook_asks(self):
        return self.fake.webhook("alpha").asks

    def test_another_origin_without_the_secret_typed_again_is_refused_with_nothing_sent_and_nothing_changed(self):
        before = self.files()
        response = self.act("harness-webhook", {"harness_webhook": OTHER_HOST})
        self.assertEqual(response.status, 400)
        self.assertIn("The harness webhook secret must be typed again", response.text)
        self.assertIn("Nothing was sent and nothing was changed.", response.text)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.webhook_asks(), [])
        self.assertEqual(self.files()[1]["webhook_secrets"][HARNESS_WEBHOOK_SECRET], GOOD)

    def test_with_the_secret_typed_again_the_address_and_the_secret_are_kept_together(self):
        response = self.act("harness-webhook", {"harness_webhook": OTHER_HOST, "webhook_secret": TYPED})
        self.assertEqual(response.status, 200)
        registration, secrets = self.files()
        self.assertEqual((registration["harness_webhook"], secrets["webhook_secrets"][HARNESS_WEBHOOK_SECRET]), (OTHER_HOST, TYPED))
        self.assertNotIn(TYPED, response.text)

    def test_a_refused_change_does_not_draw_the_typed_secret_again(self):
        response = self.act("harness-webhook", {"harness_webhook": "http://nope.example.test", "webhook_secret": TYPED})
        self.assertEqual(response.status, 400)
        self.assertNotIn(TYPED, response.text)

    def test_the_same_origin_needs_no_secret_and_keeps_the_one_stored(self):
        self.assertEqual(self.act("harness-webhook", {"harness_webhook": SAME_HOST}).status, 200)
        registration, secrets = self.files()
        self.assertEqual((registration["harness_webhook"], secrets["webhook_secrets"][HARNESS_WEBHOOK_SECRET]), (SAME_HOST, GOOD))

    def test_taking_the_address_away_needs_no_secret(self):
        self.assertEqual(self.act("harness-webhook", {"harness_webhook": ""}).status, 200)
        self.assertNotIn("harness_webhook", self.files()[0])

    def test_an_address_that_is_not_public_is_still_refused_whatever_is_typed(self):
        response = self.act("harness-webhook", {"harness_webhook": "https://127.0.0.1/run", "webhook_secret": TYPED})
        self.assertEqual(response.status, 400)
        self.assertIn("not an IP address, localhost or a single-word name", response.text)

    def test_the_secret_typed_alone_changes_only_the_secret_and_is_recorded_by_name(self):
        self.assertEqual(self.act("harness-webhook", {"harness_webhook": FIRST, "webhook_secret": TYPED}).status, 200)
        self.assertEqual(self.files()[1]["webhook_secrets"][HARNESS_WEBHOOK_SECRET], TYPED)
        recorded = " ".join(change.what for change in self.store().load_changes(10))
        self.assertIn("webhook secret harness", recorded)
        self.assertNotIn(TYPED, recorded)

    def test_the_form_asks_for_the_secret_as_a_password_field(self):
        page = self.client.get("/settings", ALPHA).text
        self.assertIn('name="webhook_secret"', page)
        self.assertIn('type="password" name="webhook_secret"', page)


class SecretLengthTest(SettingsCase):
    SHORT = "short-secret-15!"[:15]

    def test_a_webhook_secret_shorter_than_the_minimum_is_refused_in_both_forms(self):
        from qa import webhook
        self.assertEqual(webhook.SECRET_MIN, 16)
        self.sign_in()
        before = self.files()
        response = self.act("secret", {"kind": "webhook_secret", "subject": "release", "value": self.SHORT})
        self.assertEqual(response.status, 400)
        self.assertIn("at least 16 characters", response.text)
        response = self.act("harness-webhook", {"harness_webhook": FIRST, "webhook_secret": self.SHORT})
        self.assertEqual(response.status, 400)
        self.assertIn("at least 16 characters", response.text)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.act("secret", {"kind": "webhook_secret", "subject": "release", "value": "x" * 16}).status, 200)


class FirstAddressTest(SettingsCase):
    def test_an_address_set_with_no_secret_stored_is_allowed_because_nothing_can_be_carried_to_it(self):
        self.sign_in()
        self.assertEqual(self.act("harness-webhook", {"harness_webhook": FIRST}).status, 200)

    def test_a_secret_stored_before_any_address_is_not_sent_to_the_first_one_typed(self):
        self.sign_in()
        self.act("secret", {"kind": "webhook_secret", "subject": HARNESS_WEBHOOK_SECRET, "value": GOOD})
        response = self.act("harness-webhook", {"harness_webhook": FIRST})
        self.assertEqual(response.status, 400)
        self.assertIn("must be typed again", response.text)
