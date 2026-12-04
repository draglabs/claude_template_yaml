"""Tries a new value before it is kept, through the board, the git host and the app site, and says why not.

It touches only through the interfaces it is given, so a test gives the fakes. A new value is tried on a
candidate: the project as it would be with the change. A sentence quotes no key, token or address's secret.
"""
from __future__ import annotations

from typing import Optional, Sequence

from . import settings_rules as rules
from .answer import Deadline
from .refresh import key_refusal
from .registry import REGISTRATION_WHERE, SECRETS_WHERE, Project, parse_registration, parse_secrets
from .services import Services

# All the tries of one change share this budget.
TRY_BUDGET_S = 15
NOTHING_CHANGED = " Nothing was changed."
NO_ANSWER = "it did not answer"
WRONG_SHAPE = "it answered, but not in the status shape"


def candidate(project: Project, base: rules.Base, change: rules.Change, min_n: int) -> Project:
    """The project as it would be with the change, sharing its store; for trying, never for keeping."""
    registration = parse_registration(change.registration if change.registration is not None else base.registration,
                                      project.registration.project, REGISTRATION_WHERE)
    secrets = parse_secrets(change.secrets if change.secrets is not None else base.secrets, registration, SECRETS_WHERE, min_n)
    return Project(registration, secrets, project.store)


# A refused try of a key or a token says one of two things, as a status address does: the host did not answer, or it
# answered and refused. Never a status code, an exception name or a timing. The status only picks which. A 2xx that could not
# be used (empty, not JSON, too large, the wrong shape) carries no status, so it is the host not answering usefully.
ANSWERED_AND_REFUSED = (401, 403, 404)


def _answered(status: int) -> bool:
    return status in ANSWERED_AND_REFUSED or 200 <= status < 300


def run(tries: Sequence[rules.Try], tried: Project, services: Services) -> str:
    """"" when every try passed, else one sentence for the first that did not."""
    deadline = Deadline(TRY_BUDGET_S, services.monotonic)
    for one in tries:
        problem = _try(one, tried, services, deadline)
        if problem:
            return problem + NOTHING_CHANGED
    return ""


def _try(one: rules.Try, tried: Project, services: Services, deadline: Deadline) -> str:
    if one.kind == "board":
        who = services.board_for(tried, deadline).who_am_i()
        if not who.ok:
            return ("The new board key was not kept: the board answered, but refused the key or does not know this project's company."
                    if _answered(who.status) else "The new board key was not kept: the board did not answer.")
        refusal = key_refusal(who.value, tried.registration.board.company)
        return "The new board key was not kept. %s" % refusal if refusal else ""
    if one.kind == "git":
        read = services.githost_for(tried, deadline).reads_repo(one.subject)
        if read.ok:
            return ""
        return ("The new git token for %s was not kept: %s."
                % (one.subject, "the git host answered, but the token cannot read that repo" if _answered(read.status)
                   else "the git host did not answer"))
    if one.kind == "status":
        answer = services.appsite_for(tried, deadline).status(one.subject, one.environment)
        where = "The %s status address of %s was not kept" % (one.environment, one.subject)
        # Two sentences only, so a refusal does not tell a presser what is reachable from the server.
        if not answer.ok:
            return "%s: %s." % (where, WRONG_SHAPE if 200 <= answer.status < 300 else NO_ANSWER)
        if answer.value.app != one.subject or answer.value.environment != one.environment:
            return "%s: %s." % (where, WRONG_SHAPE)
        return ""
    if one.kind == "chat":
        # The model's real side sends the key to Anthropic's API (model.API_ADDRESS) and nowhere else.
        tried_key = services.model_for(tried).try_key()
        if tried_key.ok:
            return ""
        return ("The new chat key was not kept: %s." % ("Anthropic answered, but refused the key" if tried_key.status in (401, 403)
                                                         else "Anthropic did not answer"))
    raise ValueError("unknown try %r" % one.kind)
