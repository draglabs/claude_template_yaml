"""No project's name, domain or ticket prefix is in the service's code: a project is a registration file and nothing else.

Which files count. The tracked files under `qa_service/` (`git ls-files`; the test fails, never skips, when git cannot list them)
except these, which may name a project:
  - `qa_service/examples/`: the placeholder files the README tells an installer to copy;
  - `qa_service/tests/`: the tests and their fixture data (every module and file in that directory);
  - `qa_service/qa/fakes/`: test support, not shipped (the image leaves it out, see `.dockerignore`), whose default company and
    ticket prefix are the fixtures' (`acme`, `ACM`);
  - `qa_service/tools/`: the try harness (W-H13), test support that is not shipped either (the image copies only `qa/` and `bin/`),
    whose made-up projects live under `example.test`.
The service's code and templates are `qa/` (its `templates/` and `static/`), `bin/`, the `Dockerfile`, `.dockerignore` and
`requirements.txt`. None may hold a forbidden string. The README is documentation: it must not use a fixture project's name or
ticket prefix; its history sections name the project the design was carried over from, which is provenance and is not searched for.

What is forbidden is built from the fixtures the tests use: the project names they register, their companies and ticket prefixes,
and every `example.test` address (the one domain every fixture uses). A prefix counts only as `PREFIX-<digit>`, a name only as a
whole word, so ordinary English ("alpha release") is not caught unless it is one of those words; none occurs today.
"""
import os
import re
import subprocess
import unittest

import helpers
from twin_case import SPECS

HERE = os.path.dirname(os.path.abspath(__file__))
SERVICE = os.path.dirname(HERE)
NOT_CODE = ("qa_service/examples/", "qa_service/tests/", "qa_service/qa/fakes/", "qa_service/tools/")
README = "qa_service/README.md"
# Real projects the service's design was carried over from or has been run for: never named in code.
REAL = ("thankmu", "draglabs")
# A project name some tests use without registering it through `add_project` (a host such as qa.gamma.example.test).
ALSO_USED = ("gamma",)


def tracked():
    root = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=HERE, capture_output=True, text=True, check=True).stdout.strip()
    listed = subprocess.run(["git", "ls-files", "-z", "--", "qa_service"], cwd=root, capture_output=True, text=True, check=True).stdout
    names = [one for one in listed.split("\0") if one]
    assert names, "git lists no tracked file under qa_service/"
    return root, names


def fixture_words():
    """(names, companies, prefixes) the tests use: the generic fixture of helpers.py, the registrations the tests add by name, and the twin projects."""
    generic = helpers.registration("x")["board"]
    names, companies, prefixes = set(ALSO_USED), {generic["company"]}, {generic["ticket_prefix"]}
    for spec in SPECS.values():
        names.add(spec.name)
        companies.add(spec.company)
        prefixes.add(spec.prefix)
    for entry in sorted(os.listdir(HERE)):
        if entry.endswith(".py"):
            with open(os.path.join(HERE, entry), encoding="utf-8") as handle:
                names.update(re.findall(r'add_project\("([a-z][a-z0-9-]*)"', handle.read()))
    return names, companies, prefixes


def forbidden(extra_domain=True):
    names, companies, prefixes = fixture_words()
    patterns = [re.compile(r"\b%s-\d" % re.escape(one)) for one in sorted(prefixes)]
    patterns += [re.compile(r"(?<![A-Za-z0-9-])%s(?![A-Za-z0-9-])" % re.escape(one), re.IGNORECASE) for one in sorted(names | companies)]
    patterns += [re.compile(re.escape(one), re.IGNORECASE) for one in REAL]
    if extra_domain:
        patterns.append(re.compile(r"example\.test"))
    return patterns


def found_in(text, patterns):
    return sorted({match.group(0) for pattern in patterns for match in pattern.finditer(text)})


class NoProjectKnowledgeTest(unittest.TestCase):
    def test_the_words_looked_for_are_the_ones_the_fixtures_use(self):
        names, companies, prefixes = fixture_words()
        self.assertTrue({"alpha", "beta", "gamma"} <= names, names)
        self.assertTrue({"acme", "co-alpha-1", "co-beta-2"} <= companies, companies)
        self.assertTrue({"ACM", "ALP", "BET"} <= prefixes, prefixes)

    def test_the_search_finds_what_it_looks_for_and_leaves_ordinary_words_alone(self):
        patterns = forbidden()
        for text in ("see ALP-12", "https://qa.beta.example.test/", "the alpha project", "acme", "ThankMu", "co-beta-2"):
            self.assertTrue(found_in(text, patterns), text)
        for text in ("a prefix such as XYZ-1", "alphabet and betas", "ACMEcorp", "ACM and ALP-x"):
            self.assertEqual(found_in(text, patterns), [], text)

    def test_no_project_name_domain_or_ticket_prefix_is_in_the_services_code_templates_or_image(self):
        root, names = tracked()
        patterns, checked, readme = forbidden(), 0, None
        for name in names:
            if name.startswith(NOT_CODE):
                continue
            with open(os.path.join(root, name), "rb") as handle:
                text = handle.read().decode("utf-8", "replace")
            if name == README:
                readme = text
                continue
            checked += 1
            self.assertEqual(found_in(text, patterns), [], "%s names a project" % name)
        self.assertGreater(checked, 60)         # the package, its templates and scripts, the Dockerfile: it did look
        self.assertTrue(any(name.endswith("templates/release.html") for name in names))
        self.assertTrue(any(name.endswith("static/bubble.js") for name in names))
        self.assertTrue(any(name.endswith("/Dockerfile") for name in names))
        self.assertIsNotNone(readme)
        fixtures_only = [one for one in forbidden(extra_domain=False) if one.pattern.lower() not in REAL]
        self.assertEqual(found_in(readme, fixtures_only), [], "the README names a fixture project")


if __name__ == "__main__":
    unittest.main()
