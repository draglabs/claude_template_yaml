"""The view's tabs in two projects at once: one project's tab ids never select, reveal or redirect to anything of the other's."""
import html
import re

from test_two_projects_flows import Flows
from twin_case import ALPHA, BETA, other_of


def tab_ids(text):
    return [html.unescape(one) for one in re.findall(r'data-qa-tab="([^"]*)"', text)]


def current(text):
    nav = re.search(r'<nav class="qa-tabs".*?</nav>', text, re.S).group(0)
    return html.unescape(re.search(r'data-qa-tab="([^"]*)" aria-current="page"', nav).group(1))


class TwinTabsTest(Flows):
    def test_each_project_has_only_its_own_tabs_named_as_its_own_board_names_them(self):
        self.assertEqual(tab_ids(self.client.get("/", ALPHA.qa).text), ["p-alp-p-web", "planning"])
        self.assertEqual(tab_ids(self.client.get("/", BETA.qa).text), ["p-bet-p-api", "p-bet-p-docs", "planning"])
        for spec in (ALPHA, BETA):
            text = self.client.get("/", spec.qa).text
            nav = re.search(r'<nav class="qa-tabs".*?</nav>', text, re.S).group(0)
            self.assertIn(spec.apps[0]["board_project"], nav)
            self.assertNotIn(other_of(spec).apps[0]["board_project"], nav)
            self.assertNotIn(other_of(spec).planning, nav)
            self.assertIn(spec.planning, nav)                # the Planning tab is named as the registration names the board's project

    def test_the_other_projects_tab_id_opens_the_default_and_reveals_nothing_of_the_other(self):
        for spec in (ALPHA, BETA):
            other = other_of(spec)
            own_default = current(self.client.get("/", spec.qa).text)
            for foreign in tab_ids(self.client.get("/", other.qa).text):
                text = self.client.get("/?tab=" + foreign, spec.qa).text
                if foreign in tab_ids(text):
                    continue                                         # a shared id (planning) is the project's own
                self.assertEqual(current(text), own_default)
                for marker in (other.key + "-", other.prefix + "-", other.name + ".example", other.planning):
                    self.assertNotIn(marker, text, (spec.name, foreign, marker))

    def test_a_post_naming_the_other_projects_tab_goes_back_to_its_own_tab(self):
        for spec in (ALPHA, BETA):
            other = other_of(spec)
            foreign = [one for one in tab_ids(self.client.get("/", other.qa).text) if one.startswith("p-")][0]
            own = tab_ids(self.client.get("/", spec.qa).text)[0]
            response = self.post(spec, "/note", ticket=spec.tid(1), round="1", note="x", do="save", tab=foreign)
            self.assertEqual(response.header("Location"), "/?tab=%s#acts-t-%s" % (own, spec.ticket(1)))
