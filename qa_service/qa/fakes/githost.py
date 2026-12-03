"""A git host that answers from a table and records what was asked. Opens nothing."""
from __future__ import annotations

import threading
from typing import Dict, List, Tuple

from ..answer import Answer
from ..githost import GitHost


class FakeGitHost(GitHost):
    def __init__(self):
        self.ahead: Dict[str, Answer] = {}                # repo name -> its answer
        self.calls: List[Tuple[str, str, str]] = []
        self.reads: Dict[str, Answer] = {}                # repo name -> its answer to "does the token read it"
        self.read_calls: List[str] = []
        self._lock = threading.Lock()

    def commits_ahead(self, repo, base, head):
        with self._lock:
            self.calls.append((repo, base, head))
        return self.ahead.get(repo) or Answer(problem="the fake has no count for %s" % repo)

    def reads_repo(self, repo):
        with self._lock:
            self.read_calls.append(repo)
        return self.reads.get(repo) or Answer(problem="the fake has no read of %s" % repo)
