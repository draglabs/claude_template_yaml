"""W-J20: the poll remembers its version. The fault: `/view/version` builds the whole view at every poll, to digest it, though nothing it
is drawn from moved (46 to 53 ms a poll at 500 open tickets; a viewer scripting 50 polls a second took a core). Through the WSGI app
against the fake board, on a fake clock; every value is made up."""
from unittest import mock

import test_lanes_refresh as tl
import test_notes_presses as tn
from qa import view

HOST = tn.HOST


class UsedTest(tl.LanesCase):
    def setUp(self):
        super().setUp()
        self.viewer = self.sign_in("bob")
        self.refresh()
        self.refresh()

    def test_a_poll_with_nothing_moved_does_not_build_the_view(self):
        self.assertEqual(self.viewer.get("/view/version", HOST).status, 200)
        with mock.patch.object(view, "build", wraps=view.build) as build:
            for _ in range(50):
                self.assertEqual(self.viewer.get("/view/version", HOST).status, 200)
        self.assertEqual(build.call_count, 0)
