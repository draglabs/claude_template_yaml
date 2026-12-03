"""A git host that answers from a table and records what was asked. Opens nothing."""
from __future__ import annotations

import threading
from typing import Dict, List, Optional, Tuple

from ..answer import Answer
from ..githost import GitHost, Pipeline, PullRequest, Tag, TagRead


class FakeGitHost(GitHost):
    def __init__(self):
        self.ahead: Dict[str, Answer] = {}                # repo name -> its answer
        self.calls: List[Tuple[str, str, str]] = []
        self.reads: Dict[str, Answer] = {}                # repo name -> its answer to "does the token read it"
        self.read_calls: List[str] = []
        # The Release Manager's asks. `release_calls` records every one in order as (kind, repo, ...), the write included.
        self.heads: Dict[str, Answer] = {}                # repo -> the head of main
        self.on_main: Dict[Tuple[str, str], Answer] = {}  # (repo, commit) -> whether it is on main
        self.tag_answers: Dict[str, Answer] = {}          # repo -> the whole tag list as an Answer; else made from `tag_table`
        self.tag_table: Dict[str, Dict[str, Tag]] = {}    # repo -> name -> tag, what a tag read and a creation see
        self.tag_by_name: Dict[Tuple[str, str], Answer] = {}   # (repo, name) -> an answer that overrides the table
        self.pipeline_table: Dict[Tuple[str, str], Answer] = {}
        self.create_answer: Optional[Answer] = None       # what create_tag answers; None: it makes the tag and says so
        self.create_makes_tag = True                      # whether an answer that is not a success still left the tag made
        self.created: List[Tuple[str, str, str, str, str]] = []     # repo, name, commit, message, token
        self.release_calls: List[tuple] = []
        self.pulls: Dict[str, Answer] = {}                # repo -> its pull requests as an Answer; none set: a problem
        self.pull_calls: List[str] = []                   # the repo of every pull_requests ask, in order
        self.before_create = None                         # a callable a test sets: runs just before the write is answered
        self._lock = threading.Lock()

    def _note(self, *call) -> None:
        with self._lock:
            self.release_calls.append(call)

    def commits_ahead(self, repo, base, head):
        with self._lock:
            self.calls.append((repo, base, head))
        return self.ahead.get(repo) or Answer(problem="the fake has no count for %s" % repo)

    def reads_repo(self, repo):
        with self._lock:
            self.read_calls.append(repo)
        return self.reads.get(repo) or Answer(problem="the fake has no read of %s" % repo)

    def branch_head(self, repo, branch):
        self._note("head", repo, branch)
        return self.heads.get(repo) or Answer(problem="the fake has no head for %s" % repo)

    def on_branch(self, repo, commit, branch):
        self._note("on_branch", repo, commit, branch)
        return self.on_main.get((repo, commit)) or Answer(problem="the fake does not know the branches of %s" % commit[:7])

    def tags(self, repo):
        self._note("tags", repo)
        if repo in self.tag_answers:
            return self.tag_answers[repo]
        with self._lock:
            return Answer(value=tuple(self.tag_table.get(repo, {}).values()))

    def tag(self, repo, name):
        self._note("tag", repo, name)
        if (repo, name) in self.tag_by_name:
            return self.tag_by_name[(repo, name)]
        with self._lock:
            return Answer(value=TagRead(self.tag_table.get(repo, {}).get(name)))

    def pipelines(self, repo, ref):
        self._note("pipelines", repo, ref)
        return self.pipeline_table.get((repo, ref)) or Answer(value=())

    def pull_requests(self, repo):
        with self._lock:
            self.pull_calls.append(repo)
        return self.pulls.get(repo) or Answer(problem="the fake has no pull requests for %s" % repo)

    def set_pulls(self, repo: str, *pulls: PullRequest) -> None:
        self.pulls[repo] = Answer(value=tuple(pulls))

    def create_tag(self, repo, name, commit, message, token):
        if self.before_create:
            self.before_create()
        with self._lock:
            self.created.append((repo, name, commit, message, token))
            self.release_calls.append(("create_tag", repo, name, commit))
            if self.create_answer is None:
                if name in self.tag_table.get(repo, {}):
                    return Answer(problem="Tag %s already exists" % name, status=400)
                made = Tag(name, commit, False)
                self.tag_table.setdefault(repo, {})[name] = made
                return Answer(value=made, status=201)
            if self.create_makes_tag:
                self.tag_table.setdefault(repo, {}).setdefault(name, Tag(name, commit, False))
            return self.create_answer

    def set_pipelines(self, repo: str, ref: str, *pipelines: Pipeline) -> None:
        self.pipeline_table[(repo, ref)] = Answer(value=tuple(pipelines))
