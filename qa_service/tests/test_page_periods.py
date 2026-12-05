"""W-H13: the page's own timer periods (the poll, its backoff, how long a said sentence stays, the Archive's retries) can be shortened
for a try run, and only by the try harness: through the services the app is built with (`Services.page_periods`), which the real
services never set. No setting, registration key or environment variable reaches it. Without it the page is as it was."""
import dataclasses
import json
import re

import test_notes_presses as n
from qa import archive, fresh, services
from qa.services import PagePeriods

HOST = n.HOST
SHORT = PagePeriods(poll_ms=2000, ceiling_ms=8000, said_ms=10000, archive_retry_ms=(300, 600, 1200))


def config_on(page, attribute):
    found = re.search(r'%s="([^"]+)"' % attribute, page)
    return json.loads(found.group(1).replace("&#34;", '"')) if found else None


class WithoutTheHarnessTest(n.Case):
    def test_the_numbers_are_today_s_and_the_real_services_carry_none(self):
        self.assertEqual(fresh.config(), {"poll_ms": 20000, "ceiling_ms": 120000, "said_ms": 60000})
        self.assertEqual(archive.config(), '{"retry_ms": [1500, 3000, 6000, 12000, 24000]}')
        self.assertIsNone(services.real().page_periods)
        self.assertIsNone(self.fake.services.page_periods)

    def test_the_page_carries_today_s_numbers(self):
        for name in (fresh.SWITCH, archive.SWITCH):
            self.registry_store().set_switch(name, True)
        page = self.page()
        self.assertEqual(config_on(page, "data-qa-refresh"), {"ceiling_ms": 120000, "poll_ms": 20000, "said_ms": 60000})
        self.assertEqual(config_on(page, "data-qa-archive-config"), {"retry_ms": [1500, 3000, 6000, 12000, 24000]})


class WithTheHarnessTest(n.Case):
    def setUp(self):
        super().setUp()
        self.app = n.App(self.load_registry(), self.clock, dataclasses.replace(self.fake.services, page_periods=SHORT))
        self.client = self.sign_in("alice")

    def test_the_page_carries_the_shorter_numbers(self):
        for name in (fresh.SWITCH, archive.SWITCH):
            self.registry_store().set_switch(name, True)
        page = self.page()
        self.assertEqual(config_on(page, "data-qa-refresh"), {"ceiling_ms": 8000, "poll_ms": 2000, "said_ms": 10000})
        self.assertEqual(config_on(page, "data-qa-archive-config"), {"retry_ms": [300, 600, 1200]})

    def test_a_period_that_is_not_a_whole_number_of_milliseconds_or_would_hammer_the_service_is_refused(self):
        for bad in (dict(poll_ms=0), dict(ceiling_ms=-1), dict(said_ms=1.5), dict(archive_retry_ms=()), dict(archive_retry_ms=(100, 0)),
                    dict(poll_ms=1), dict(archive_retry_ms=(99,)), dict(pending_ms=(5,)), dict(held_ms=()), dict(poll_ms=True)):
            with self.assertRaises(ValueError, msg=bad):
                dataclasses.replace(SHORT, **bad)
