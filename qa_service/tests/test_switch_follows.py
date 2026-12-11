"""W-J9: the settings page says, by the feature switches, how soon the view follows a switch: the lists' floor (fresh.LISTS_FLOOR_S),
or a try run's shorter one, never a number written in the template."""
import dataclasses
import os

import helpers
import switch_help
from qa import fresh, settings_page, wsgi
from qa.services import PagePeriods
from settings_case import ALPHA, SettingsCase

NAME = "made-up-feature"

TEMPLATE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qa", "templates", "settings.html")


class FollowsTest(SettingsCase):
    def setUp(self):
        super().setUp()
        self.app = wsgi.App(self.load_registry(), self.clock, self.fake.services)
        self.client = helpers.Client(self.app)
        self.sign_in()

    def short(self, lists_floor_ms):
        periods = PagePeriods(poll_ms=2000, ceiling_ms=8000, said_ms=10000, archive_retry_ms=(300,), lists_floor_ms=lists_floor_ms,
                              ticket_floor_ms=1000)
        self.app.services = dataclasses.replace(self.app.services, page_periods=periods)

    def intro(self):
        with switch_help.declared(NAME):
            text = self.client.get("/settings", ALPHA).text
        return text.split("<h2>Feature switches</h2>", 1)[1].split("<table>", 1)[0]

    def test_the_intro_says_the_view_follows_a_switch_within_the_lists_floor(self):
        intro = self.intro()
        self.assertIn("The view follows a switch within %d seconds" % fresh.LISTS_FLOOR_S, intro)
        self.assertIn("turned off and on again inside that time can take up to %d seconds more to show." % fresh.LISTS_FLOOR_S, intro)

    def test_with_a_try_run_s_short_floor_it_says_the_short_one(self):
        self.short(1000)
        self.assertIn("The view follows a switch within 1 second:", self.intro())
        self.short(2500)
        self.assertIn("The view follows a switch within 2.5 seconds:", self.intro())

    def test_the_number_is_not_written_in_the_template(self):
        with open(TEMPLATE, encoding="utf-8") as handle:
            self.assertNotIn("%d seconds" % fresh.LISTS_FLOOR_S, handle.read())

    def test_the_words_are_made_from_the_seconds_given(self):
        self.assertIn("within 10 seconds", settings_page.follows_words(10))
        self.assertIn("within 1 second:", settings_page.follows_words(1.0))
        self.assertIn("within 0.5 seconds", settings_page.follows_words(0.5))

