"""W-H9 in two projects at once: one project's rundowns to read, its Rundown read and the rundown text it keeps never show on, or act
for, the other; and the switch is the project's own."""
import re

from qa import rundowns
from test_two_projects_flows import Flows
from twin_case import ALPHA, BETA, other_of


def label_of(spec):
    return spec.key + "-l7"


def closed_row(spec, n):
    labels = [{"id": label_of(spec), "name": rundowns.LABEL}]
    return {"id": spec.tid(n), "identifier": spec.ticket(n), "title": "%s closed %d" % (spec.key, n), "labels": labels,
            "labelIds": [label_of(spec)], "updatedAt": "2026-12-02T10:00:00Z", "projectId": "%s-p-%s" % (spec.key, spec.apps[0]["name"]),
            "status": "done", "companyId": spec.company}


class TwinRundownsTest(Flows):
    def setUp(self):
        super().setUp()
        for spec in (ALPHA, BETA):
            board = self.fake.board(spec.name)
            board.label_ids[rundowns.LABEL] = label_of(spec)
            board.rows_by_label[label_of(spec)] = [closed_row(spec, 40)]
            board.issues[spec.tid(40)] = closed_row(spec, 40)
            board.comments_by_issue[spec.tid(40)] = [{"body": "the rundown of %s" % spec.name, "createdAt": "2026-12-02T09:00:00Z",
                                                       "authorType": "agent"}]

    def read(self, spec):
        self.client.get("/", spec.qa)
        self.drain()
        self.client.get("/", spec.qa)
        self.drain()

    def test_the_switch_is_each_projects_own_and_each_shows_only_its_own_rundowns(self):
        self.store(ALPHA).set_switch(rundowns.SWITCH, True)
        for spec in (ALPHA, BETA):
            self.read(spec)
        alpha, beta = self.client.get("/", ALPHA.qa).text, self.client.get("/", BETA.qa).text
        self.assertIn("the rundown of alpha", alpha)
        self.assertNotIn("Rundowns to read", beta)
        self.assertNotIn("closed_with_label", [name for name, _ in self.fake.board(BETA.name).calls])
        self.store(BETA).set_switch(rundowns.SWITCH, True)
        self.read(BETA)
        beta = self.client.get("/", BETA.qa).text
        for spec, text in ((ALPHA, alpha), (BETA, beta)):
            other = other_of(spec)
            self.assertIn("the rundown of %s" % spec.name, text)
            self.assertNotIn("the rundown of %s" % other.name, text)
            self.assertIsNone(re.search(r"\b%s-\d+" % other.prefix, text))
            self.assertNotIn(other.name, self.store(spec).load_rundowns().body)

    def test_rundown_read_on_one_project_reads_and_writes_only_its_own_board(self):
        for spec in (ALPHA, BETA):
            self.store(spec).set_switch(rundowns.SWITCH, True)
            self.read(spec)
        before = self.calls(BETA)
        response = self.post(ALPHA, "/press", ticket=ALPHA.tid(40), kind="rundown", stay="0", inplace=True)
        self.assertIn("fdr_review_pending is removed from %s" % ALPHA.ticket(40), response.text)
        self.assertEqual(self.fake.board(ALPHA.name).writes[-1]["labels"], [])
        self.assertEqual(self.calls(BETA), before)
        # alpha's ticket id posted to beta: beta holds no such rundown, so nothing is read or sent there.
        refused = self.post(BETA, "/press", ticket=ALPHA.tid(40), kind="rundown", stay="0", inplace=True)
        self.assertNotIn("removed", refused.text)
        self.assertEqual(self.fake.board(BETA.name).writes, [])
        self.assertEqual(self.store(BETA).all_presses(), [])
