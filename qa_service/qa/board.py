"""The board: one company on a project's Paperclip board, reached with that project's own key.

Reads only, in this item. Every method answers a value or one sentence. The key is never in an
answer. The real side is board_http.py, the fake is fakes/board.py.
"""
from __future__ import annotations

from urllib.parse import quote

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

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
    """Where a person reads a ticket; the board's links carry the ticket prefix. The identifier is the board's word: it is one
    segment of the path whatever it holds (a `/`, `..`, `?` or `#` in it is quoted), so the link is to that ticket's place on the
    registered board and nowhere else on it."""
    return "%s/%s/issues/%s" % (api_base(base_url), prefix, quote(identifier, safe=""))


# The only statuses the service sets on a ticket it updates (W-J22): `in_progress` when a press hands a ticket to an agent, `todo` when
# Start takes it out of the Backlog, `blocked` when Start finds it waiting on an open ticket. A new ticket is `todo`.
SETTABLE_STATUSES = ("in_progress", "todo", "blocked")
NEW_ISSUE_STATUS = "todo"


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

    def closed_tickets(self, limit: int) -> Answer[List[Dict[str, Any]]]:
        """The company's closed tickets, at most `limit` (the Archive's one list call, W-H11). The board is not known to sort or page
        it: which ones it answers is the board's choice, and the caller sorts them."""
        raise NotImplementedError

    def open_tickets(self, statuses: Sequence[str], limit: int) -> Answer[List[Dict[str, Any]]]:
        """The company's open tickets in `statuses`, labelled or not, at most `limit` (W-J4, the lanes' one list call)."""
        raise NotImplementedError

    def goals(self) -> Answer[List[Dict[str, Any]]]:
        """The company's goals (W-J4); a board with none answers an empty list."""
        raise NotImplementedError

    def runs(self, limit: int) -> Answer[List[Dict[str, Any]]]:
        """The company's newest `limit` heartbeat runs: one read, for where a pressed ticket is."""
        raise NotImplementedError

    def comments(self, issue_id: str, newest: Optional[int] = None) -> Answer[List[Dict[str, Any]]]:
        """A ticket's comments, the newest `newest` of them."""
        raise NotImplementedError

    def issue(self, issue_id: str) -> Answer[Dict[str, Any]]:
        """One ticket, read fresh, by its id."""
        raise NotImplementedError

    def add_comment(self, issue_id: str, body: str) -> Answer[Dict[str, Any]]:
        """One comment on one ticket."""
        raise NotImplementedError

    def update_issue(self, issue_id: str, *, comment: str = "", label_ids: Optional[Sequence[str]] = None,
                     assignee_agent_id: str = "", status: str = "", clear_user: bool = False) -> Answer[Dict[str, Any]]:
        """One update that carries the comment with the labels, the assignee and the status, so a press that
        reassigns wakes only the new holder. `label_ids` is the whole set the ticket should carry; None leaves
        them alone. `clear_user` (W-J22): `assigneeUserId: null` in the same update, as a ticket has one assignee and a press hands a
        person's ticket to an agent. Five fields and no more. An empty `comment` sends none: a press's finish is the same update without it."""
        raise NotImplementedError

    def create_issue(self, *, title: str, description: str, assignee_agent_id: str, project_id: str) -> Answer[Dict[str, Any]]:
        """One top-level ticket in one project, assigned to one agent."""
        raise NotImplementedError
