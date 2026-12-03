"""The board: one company on a project's Paperclip board, reached with that project's own key.

Reads only, in this item. Every method answers a value or one sentence. The key is never in an
answer. The real side is board_http.py, the fake is fakes/board.py.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from .answer import Answer


@dataclass(frozen=True)
class Identity:
    """What the key says it is: the companies it reaches and whether it is an instance admin."""
    company_ids: Tuple[str, ...]
    instance_admin: bool


def api_base(base_url: str) -> str:
    """The board's root, without a trailing `/` or `/api`."""
    base = base_url.rstrip("/")
    return base[:-len("/api")] if base.endswith("/api") else base


def issue_url(base_url: str, prefix: str, identifier: str) -> str:
    """Where a person reads a ticket; the board's links carry the ticket prefix."""
    return "%s/%s/issues/%s" % (api_base(base_url), prefix, identifier)


class Board:
    def who_am_i(self) -> Answer[Identity]:
        raise NotImplementedError

    def labels(self) -> Answer[Dict[str, str]]:
        """The company's labels, name to id."""
        raise NotImplementedError

    def projects(self) -> Answer[Dict[str, str]]:
        """The company's projects, id to name."""
        raise NotImplementedError

    def agents(self) -> Answer[List[Dict[str, Any]]]:
        """The company's agents, each with its name and metadata."""
        raise NotImplementedError

    def issues_with_label(self, label_id: str) -> Answer[List[Dict[str, Any]]]:
        raise NotImplementedError

    def issues_with_status(self, status: str) -> Answer[List[Dict[str, Any]]]:
        """The company's tickets in one status (`done`)."""
        raise NotImplementedError

    def comments(self, issue_id: str, newest: Optional[int] = None) -> Answer[List[Dict[str, Any]]]:
        """A ticket's comments, the newest `newest` of them."""
        raise NotImplementedError
