"""One project's pull requests never show on another's, and a repo that is not registered is never asked."""
import re

from qa.githost import OPEN, PullRequest
from twin_case import ALPHA, BETA, TwinCase, other_of

SPECS = (ALPHA, BETA)


def diff(spec, repo, n):
    return "https://git.%s.example.test/%s-group/%s/-/merge_requests/%d/diffs" % (spec.name, spec.name, repo, n)


def pr(spec, repo, n, branch):
    return PullRequest(repo, n, OPEN, branch, "Title of %s %d" % (spec.name, n), diff(spec, repo, n))


class PullsTest(TwinCase):
    def setUp(self):
        super().setUp()
        for spec in SPECS:
            self.assertEqual(self.sign_in(spec).status, 303)

    def view(self, spec):
        response = self.client.get("/", spec.qa)
        self.assertEqual(response.status, 200)
        return response.text

    def settle(self, spec):
        self.view(spec)
        self.drain()
        self.view(spec)
        self.drain()
        return self.view(spec)

    def test_each_project_shows_its_own_pull_requests_and_none_of_the_others_even_for_the_same_number_and_branch(self):
        for spec in SPECS:
            first = spec.apps[0]["name"]
            # the same number, and a branch that begins with the OTHER project's identifier too: one project's list is never read for another
            self.fake.githost(spec.name).set_pulls(first, pr(spec, first, 5, "%s-1-work" % spec.prefix), pr(spec, first, 6, "%s-1-x" % other_of(spec).prefix))
        pages = {spec.name: self.settle(spec) for spec in SPECS}
        for spec in SPECS:
            text = pages[spec.name]
            first = spec.apps[0]["name"]
            self.assertIn(diff(spec, first, 5), text)
            self.assertNotIn(diff(spec, first, 6), text)                  # its branch carries the other project's prefix
            self.assertNotIn(".%s.example.test" % other_of(spec).name, re.sub(r"https://[a-z.]*%s[a-z.]*" % spec.name, "", text))
            self.assertNotIn("Title of %s" % other_of(spec).name, text)

    def test_a_project_acted_on_leaves_the_other_untouched_and_the_hosts_asked_are_its_own(self):
        with self.only(ALPHA):
            self.fake.githost("alpha").set_pulls("web", pr(ALPHA, "web", 5, "ALP-1-work"))
            self.settle(ALPHA)
        self.assertEqual(self.fake.githost("alpha").pull_calls, ["web"])
        self.assertEqual(self.fake.githost("beta").pull_calls, [])
        with self.only(BETA):
            for repo in ("api", "docs"):
                self.fake.githost("beta").set_pulls(repo, pr(BETA, repo, 9, "BET-1-work"))
            self.settle(BETA)
        self.assertEqual(sorted(self.fake.githost("beta").pull_calls), ["api", "docs"])
        self.assertEqual(self.fake.githost("alpha").pull_calls, ["web"])
        page = self.view(BETA)
        self.assertIn(diff(BETA, "api", 9), page)
        self.assertIn(diff(BETA, "docs", 9), page)
        self.assertIn("api Pull request 9", page)                          # two repos: each link says which

    def test_a_planning_ticket_shows_its_pull_requests_too(self):
        self.fake.githost("alpha").set_pulls("web", pr(ALPHA, "web", 8, "ALP-20-plan"))
        page = self.settle(ALPHA)
        self.assertIn(diff(ALPHA, "web", 8), page[page.index("New ticket, and planning tickets"):])

    def test_a_repo_of_the_other_project_is_never_asked_and_a_list_kept_for_a_repo_no_longer_registered_is_not_drawn(self):
        self.fake.githost("alpha").set_pulls("web", pr(ALPHA, "web", 5, "ALP-1-work"))
        self.settle(ALPHA)
        # a row left behind for a repo the registration does not name
        store = self.store(ALPHA)
        store.keep_pulls("gone", self.clock(), '[{"repo": "gone", "number": 1, "state": "open", "branch": "ALP-1-z", "title": "t", "diff_url": "%s"}]'
                         % diff(ALPHA, "gone", 1), "")
        text = self.view(ALPHA)
        self.assertNotIn("merge_requests/1/diffs", text)
        self.assertIn(diff(ALPHA, "web", 5), text)
        self.assertEqual(self.fake.githost("alpha").pull_calls, ["web"])
