"""A press of a release button, in order, from the fresh reads to the tag and what the git host answered.

Touches the app site and the git host through the interfaces it is given, and the store. What decides is release_decision.
One press at a time per tab (refresh.release_lock). The approval is recorded before anything is sent; a tag is created at most once for
an approval, and never when a tag of that name exists. The release token is taken from the project's secrets here and handed to
`create_tag` alone: every read goes by the read-only token inside the git host.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Mapping, Optional, Tuple

from . import releases, release_decision as decision, release_follow as follow, statuses
from .redact import redact
from .answer import Answer, Deadline
from .appsite import DEV, PRODUCTION
from .view import when_words
from .registry import releases_of
from .refresh import FOLLOW_STEPS, release_lock

LOCK_WAIT_S = 5
READ_BUDGET_S = 20
WRITE_BUDGET_S = 20
# A confirmation counts only for an ask made this recently; a held release may be checked after this long.
ASK_VALID_S = 15 * 60
RECHECK_AFTER_S = follow.RECHECK_AFTER_S
BUSY = "Another press of this tab is in progress. Nothing was sent. Try again in a moment."
UNKNOWN_TAB = "There is no release by that name. Nothing was sent."
STOPPED = "The press stopped on an error before anything was sent, so no tag was made. Nothing was sent."
SETTINGS_MOVED = ("The project's settings were changed while this was being pressed, so nothing was sent. "
                  "Look at the page again and press again. Nothing was sent.")


@dataclass(frozen=True)
class Outcome:
    state: str                   # refused, confirm, tagged, unconfirmed or busy
    sentence: str
    unsettled: Tuple[Tuple[str, str], ...] = ()
    tag: str = ""


def in_flight_words(row) -> str:
    return "%s is %s" % (row.tag_name or "a release", row.state.replace("_", " "))


def _read_statuses(request, repo) -> None:
    """Asks the app for what dev and production run now and keeps the answers, so a decision is made from a current word."""
    services = request.app.services
    site = services.appsite_for(request.project, Deadline(READ_BUDGET_S, services.monotonic))
    for environment, address in ((DEV, repo.dev_status_url), (PRODUCTION, repo.prod_status_url)):
        if address:
            answer = site.status(repo.name, environment)
            request.store.keep_asked(repo.name, environment, request.now, answer.value.to_json() if answer.ok else None, answer.problem)


def _settle_left_behind(request, release, host) -> None:
    """With the tab's lock held, an approval still `approved`, `sending` or `unconfirmed` belongs to no request: a crash or a lost
    answer. `approved` means nothing was sent; the others are settled by reading the tag by name."""
    store = request.store
    row = store.release_in_flight(release.name)
    if row is None or row.state not in (follow.APPROVED, follow.SENDING, follow.UNCONFIRMED):
        return
    tag = host.tag(release.repo, row.tag_name) if row.state != follow.APPROVED else None
    move = follow.next_move(follow.Approval(row.state, row.commit, row.tag_name, row.version, row.tagged_at), tag,
                            Answer(value=()), statuses.Seen(statuses.NOT_ASKED), request.now)
    if (move.state, move.reason) != (row.state, row.reason):
        store.set_release_state(row.id, move.state, move.reason, request.now, None,
                                request.now if move.state == follow.TAGGED and row.tagged_at is None else None)


def press(request, tab: str, form: Mapping[str, str]) -> Outcome:
    project, store, services = request.project, request.store, request.app.services
    release = releases.named(_releases(project), tab)
    if release is None:
        return Outcome("refused", UNKNOWN_TAB)
    asked_version = form.get("version", "").strip()
    page_commit = form.get("commit", "").strip()
    comment = decision.clean_comment(form.get("comment", ""))
    confirmed = form.get("confirm") == "yes"
    shown = tuple(one for one in form.get("confirmed", "").split(",") if one) if confirmed else ()
    parsed = releases.parse_version(asked_version)
    name_asked = release.tag_name(parsed) if parsed else ""
    token = project.secrets.release_tokens.get(release.repo, "")
    if not token:
        # No call of any kind: there is no button for this, so a post for it is not from this page. It is still on the record.
        made = store.record_approval(tab=release.name, username=request.user, now=request.now, commit=page_commit[:64], version=asked_version[:40],
                                     tag_name=name_asked, comment=comment[:decision.COMMENT_MAX], unsettled=[], overridden=[])
        sentence = decision.decide(_facts(release, False, None, page_commit, None, None, None, asked_version, "", (), confirmed, comment, request.user)).sentence
        store.set_release_state(made.id, follow.REFUSED, sentence, request.now)
        return Outcome("refused", sentence)
    lock = release_lock(project.registration.project, release.name)
    if not lock.acquire(timeout=LOCK_WAIT_S):
        return Outcome("busy", BUSY)
    try:
        return _press_locked(request, release, token, asked_version, page_commit, comment, confirmed, name_asked, shown)
    finally:
        lock.release()


def _releases(project) -> List[releases.Release]:
    return releases_of(project.registration)


def _facts(release, has_token, dev_commit, page_commit, on_main, tags, named_tag, asked_version, in_flight, unsettled, confirmed, comment, approver,
           shown=(), failed=()):
    return decision.Facts(confirmed_names=shown, failed_reads=failed, release=release, has_token=has_token, dev_commit=dev_commit, page_commit=page_commit, on_main=on_main, tags=tags,
                          named_tag=named_tag, asked_version=asked_version, in_flight=in_flight, unsettled=unsettled, confirmed=confirmed,
                          comment=comment, approver=approver)


def _same_target(one, other) -> bool:
    """Whether two states of a project name the same git host, repos, releases and tokens: what a press goes by."""
    return ((one.registration.git_api_url, one.registration.repos, one.registration.releases, one.secrets.repo_tokens, one.secrets.release_tokens)
            == (other.registration.git_api_url, other.registration.repos, other.registration.releases, other.secrets.repo_tokens,
                other.secrets.release_tokens))


def _record(request, release, page_commit: str, asked_version: str, name_asked: str, comment: str):
    """Records the approval under the project's one lock, the lock a change on the settings page is made under, so a change and a press
    cannot both pass: the page's guard sees this approval, or this press sees that change. None when the lock cannot be had."""
    registry, store = request.registry, request.store
    lock = registry.lock(request.project.registration.project)
    if not lock.acquire(timeout=LOCK_WAIT_S):
        return None
    try:
        made = store.record_approval(tab=release.name, username=request.user, now=request.now, commit=page_commit[:64], version=asked_version[:40],
                                     tag_name=name_asked, comment=comment[:decision.COMMENT_MAX], unsettled=[], overridden=[])
        moved = not _same_target(registry.current(request.project.registration.project), request.project)
        return made, moved
    finally:
        lock.release()


def _press_locked(request, release, token: str, asked_version: str, page_commit: str, comment: str, confirmed: bool, name_asked: str,
                  shown: Tuple[str, ...] = ()) -> Outcome:
    project, store, services = request.project, request.store, request.app.services
    host = services.githost_for(project, Deadline(READ_BUDGET_S, services.monotonic))
    _settle_left_behind(request, release, host)
    # 3. Record the approval first, with what the form carried: whatever happens next, it is on the record.
    recorded = _record(request, release, page_commit, asked_version, name_asked, comment)
    if recorded is None:
        return Outcome("busy", BUSY)
    made, moved = recorded
    if not made.stands:
        flying = in_flight_words(store.release_in_flight(release.name))
        return Outcome("refused", decision.decide(_facts(release, True, None, page_commit, None, None, None, asked_version, flying, (), False,
                                                         comment, request.user)).sentence)
    if moved:
        store.set_release_state(made.id, follow.REFUSED, SETTINGS_MOVED, request.now)
        return Outcome("refused", SETTINGS_MOVED)
    try:
        return _decide_and_send(request, release, token, asked_version, page_commit, comment, confirmed, name_asked, shown, host, made)
    except Exception:
        # No approval is left `approved` by a press that failed: it says nothing was sent. One already `sending` stays so, for a read to settle.
        store.refuse_if_approved(made.id, STOPPED, request.now)
        raise


def _decide_and_send(request, release, token: str, asked_version: str, page_commit: str, comment: str, confirmed: bool, name_asked: str,
                     shown, host, made) -> Outcome:
    project, store, services = request.project, request.store, request.app.services
    repo = next(one for one in project.registration.repos if one.name == release.repo)
    secrets = (token,) + project.secrets.all_values()
    # 2. Read fresh. A read that does not give a value is named, and refuses: it is never taken as "fine".
    _read_statuses(request, repo)
    rows = store.load_statuses()
    dev = statuses.for_repo(repo, DEV, rows)
    dev_commit = dev.status.commit if dev.current and dev.status is not None else None
    failed = []
    head = host.branch_head(release.repo, releases.MAIN)
    if not head.ok and releases.DEV_BEHIND_MAIN in release.unsettled:
        failed.append("the head of main")
    on_main = host.on_branch(release.repo, dev_commit, releases.MAIN) if dev_commit else Answer(problem="dev's commit is not known")
    tag_list = host.tags(release.repo)
    tag_names = [(tag.name, tag.commit) for tag in tag_list.value] if tag_list.ok else None
    named = None
    if name_asked and tag_list.ok:
        one = host.tag(release.repo, name_asked)
        named = (one.value.tag.name, one.value.tag.commit) if one.ok and one.value.tag else None
        if not one.ok:
            failed.append("whether a tag of that name exists")
    run = store.latest_run(repo.name, dev_commit) if dev_commit else None
    summary = {"failed": run.row.failed, "skipped": run.row.skipped} if run else None
    posted_age = request.now - dev.at if dev.state == statuses.POSTED and dev.at is not None and not repo.dev_status_url else None
    unsettled = decision.unsettled_now(release, summary, dev_commit, head.value if head.ok else None, posted_age)
    names = [one for one, _ in unsettled]
    ask = store.find_ask(release.name, request.user, page_commit[:64], asked_version[:40], list(shown), request.now - ASK_VALID_S) \
        if confirmed and shown else None
    store.set_release_facts(made.id, names, [one for one in names if ask is not None and one in shown])
    # 4. Check, from those reads.
    verdict = decision.decide(_facts(release, True, dev_commit, page_commit, on_main.value if on_main.ok else None, tag_names, named,
                                     asked_version, "", unsettled, ask is not None, comment, request.user, shown, tuple(failed)))
    if verdict.verdict == decision.REFUSE:
        store.set_release_state(made.id, follow.REFUSED, verdict.sentence, request.now)
        return Outcome("refused", verdict.sentence)
    if verdict.verdict == decision.CONFIRM:
        store.set_release_state(made.id, follow.ASKED, "Asked to confirm what is unsettled; not sent. " + verdict.sentence, request.now)
        return Outcome("confirm", verdict.sentence, verdict.unsettled, tag=name_asked)
    # 6. Create the tag: the durable mark that it is being sent first, then the one write.
    plan = verdict.tag
    if not store.claim_sending(made.id, request.now):
        return Outcome("refused", "This approval is no longer the one standing, so nothing was sent.")
    writer = services.githost_for(project, Deadline(WRITE_BUDGET_S, services.monotonic))
    answer = writer.create_tag(release.repo, plan.name, plan.commit, plan.message, token)
    if answer.ok:
        store.set_release_state(made.id, follow.TAGGED, "The tag was made.", request.now, None, request.now)
        _follow(request)
        return Outcome("tagged", "Tagged %s at %s. It is followed from here to production." % (plan.name, plan.commit[:7]), tag=plan.name)
    if not answer.unknown and not (400 <= answer.status < 500):
        said = redact(answer.problem, secrets)
        store.set_release_state(made.id, follow.REFUSED, said, request.now)
        return Outcome("refused", "The git host was not asked, or refused, so nothing was made: %s" % said)
    # 7. A refusal by the host, or an answer that was lost: read the tag by name, with the read-only token, and never send the creation again.
    found = host.tag(release.repo, plan.name)
    if found.ok and found.value.tag is not None and found.value.tag.commit == plan.commit:
        store.set_release_state(made.id, follow.TAGGED, "The tag is there at the approved commit; the git host's answer was a refusal or was lost.",
                                request.now, None, request.now)
        _follow(request)
        return Outcome("tagged", "Tagged %s at %s. The git host's answer was lost or refused, and the tag is there. It is followed from here to production."
                       % (plan.name, plan.commit[:7]), tag=plan.name)
    if found.ok and found.value.tag is not None:
        reason = "A tag named %s exists on another commit, not the one approved. Look at the git host." % plan.name
        store.set_release_state(made.id, follow.REFUSED, reason, request.now)
        return Outcome("refused", reason)
    if not answer.unknown and found.ok:
        said = redact(answer.problem, secrets)
        store.set_release_state(made.id, follow.REFUSED, said, request.now)
        return Outcome("refused", "The git host refused to create %s, so nothing was made: %s" % (plan.name, said))
    # Not known: the host never gave a usable answer, or refused and the tag could not be read afterwards to say whether it was made.
    how = ("refused it (HTTP %d) and the tag could not be read afterwards" % answer.status) if not answer.unknown else \
        "did not give a usable answer%s" % ("" if found.ok else " and the tag could not be read afterwards")
    reason = ("It is not known whether %s was created: the git host %s. This tab is held and nothing will be sent again for this approval. %s"
              % (plan.name, how, follow.held_ends()))
    store.set_release_state(made.id, follow.UNCONFIRMED, redact(reason, secrets), request.now)
    _follow(request)
    return Outcome("unconfirmed", reason)


def recheck(request, tab: str) -> Outcome:
    """The way out of a tab held as `unconfirmed`: read the tag by name with the read-only token, and never write. Offered some minutes
    after the press. At the approved commit it is `tagged`; at another commit `refused`; absent, it is given up and the tab is free."""
    project, store, services = request.project, request.store, request.app.services
    release = releases.named(_releases(project), tab)
    if release is None:
        return Outcome("refused", UNKNOWN_TAB)
    lock = release_lock(project.registration.project, release.name)
    if not lock.acquire(timeout=LOCK_WAIT_S):
        return Outcome("busy", BUSY)
    try:
        row = store.release_in_flight(release.name)
        if row is None or row.state not in (follow.UNCONFIRMED, follow.SENDING):
            return Outcome("refused", "Nothing is held on this tab, so there is nothing to check. Nothing was changed.")
        left = RECHECK_AFTER_S - (request.now - row.approved_at)
        if left > 0:
            return Outcome("refused", "It is too soon to give up on %s: it can be checked again in %d minutes. Nothing was changed." % (row.tag_name, int(left // 60) + 1))
        host = services.githost_for(project, Deadline(READ_BUDGET_S, services.monotonic))
        found = host.tag(release.repo, row.tag_name)
        if not found.ok:
            return Outcome("refused", "The tag could not be read just now, so nothing was changed.")
        tag = found.value.tag
        if tag is not None and tag.commit == row.commit:
            store.set_release_state(row.id, follow.TAGGED, "The tag is there at the approved commit; found by %s." % request.user, request.now, None, request.now)
            _follow(request)
            return Outcome("tagged", "%s is there at the approved commit. It is followed from here to production." % row.tag_name, tag=row.tag_name)
        if tag is not None:
            reason = "A tag named %s exists on another commit, not the one approved. Look at the git host." % row.tag_name
            store.set_release_state(row.id, follow.REFUSED, reason, request.now)
            return Outcome("refused", reason)
        reason = "%s%s: the tag was absent at %s. Nothing was sent by this check." % (follow.GIVEN_UP, request.user, when_words(request.now))
        store.set_release_state(row.id, follow.REFUSED, reason, request.now)
        return Outcome("refused", reason)
    finally:
        lock.release()


def _follow(request) -> None:
    request.app.refresher.read_behind(request.project, FOLLOW_STEPS)
