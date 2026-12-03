import helpers  # noqa: F401
from release_case import DEV, QA, RELEASE, ReleaseCase


def git_calls(case):
    return (case.git.release_calls, case.git.calls, case.git.read_calls)


class ReadsTest(ReleaseCase):
    def test_the_view_and_its_refreshes_make_no_git_host_call_with_a_release_registered(self):
        self.sign_in(host=QA)
        self.client.get("/", QA)
        self.fake.run_behind()
        self.client.get("/", QA)
        self.fake.run_behind()
        self.assertEqual(git_calls(self), ([], [], []))

    def test_the_status_page_makes_only_the_reads_it_made_before_and_none_of_the_releases(self):
        self.sign_in(host=QA)
        self.client.get("/status", QA)
        self.fake.run_behind()
        self.client.get("/status", QA)
        self.fake.run_behind()
        self.assertEqual(self.git.release_calls, [])

    def test_opening_the_release_manager_reads_the_head_the_tags_and_the_commit_and_nothing_else_for_a_press_free_tab(self):
        self.client.get("/release", RELEASE)
        self.assertEqual(git_calls(self), ([], [], []))          # the page is drawn from what is kept; the read is behind it
        self.fake.run_behind()
        self.assertEqual([call[0] for call in self.git.release_calls], ["head", "tags", "on_branch"])
        self.assertEqual(self.git.created, [])
        self.assertEqual(self.fake.delayed, [])                  # nothing in flight: nothing is followed

    def test_each_open_reads_again_and_only_an_open_does(self):
        self.client.get("/release", RELEASE)
        self.fake.run_behind()
        self.git.release_calls.clear()
        self.fake.run_behind()
        self.fake.run_later()
        self.assertEqual(self.git.release_calls, [])
        self.client.get("/release", RELEASE)
        self.fake.run_behind()
        self.assertEqual(len(self.git.release_calls), 3)

    def test_a_press_is_five_git_host_calls_and_two_status_asks_then_the_follow(self):
        token = self.csrf()
        self.fake.run_behind()
        self.git.release_calls.clear()
        self.site.calls.clear()
        self.press(csrf_token=token)
        self.assertEqual([call[0] for call in self.git.release_calls], ["head", "on_branch", "tags", "tag", "create_tag"])
        self.assertEqual(sorted(self.site.calls), [("app", "dev"), ("app", "production")])
        self.git.release_calls.clear()
        self.fake.run_behind()
        self.assertEqual([call[0] for call in self.git.release_calls], ["pipelines"])


class NoReleaseTest(ReleaseCase):
    releases = []
    tokens = None

    def test_nothing_is_read_when_no_release_is_registered(self):
        self.board.calls.clear()
        self.site.calls.clear()
        text = self.client.get("/release", RELEASE).text
        self.fake.run_behind()
        self.assertIn("No release is registered", text)
        self.assertEqual((git_calls(self), self.board.calls, self.site.calls, self.fake.tasks), (([], [], []), [], [], []))
