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
from .answer import Answer, Deadline
from .appsite import DEV, PRODUCTION
from .refresh import FOLLOW_STEPS, release_lock

LOCK_WAIT_S = 5
READ_BUDGET_S = 20
WRITE_BUDGET_S = 20
BUSY = "Another press of this tab is in progress. Nothing was sent. Try again in a moment."
UNKNOWN_TAB = "There is no release by that name. Nothing was sent."
REDACTED = "[token]"


@dataclass(frozen=True)
class Outcome:
    state: str                   # refused, confirm, tagged, unconfirmed or busy
    sentence: str
    unsettled: Tuple[Tuple[str, str], ...] = ()
    tag: str = ""


def redact(text: str, secrets) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, REDACTED)
    return text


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
    from .registry import releases_of
    return releases_of(project.registration)


def _facts(release, has_token, dev_commit, page_commit, on_main, tags, named_tag, asked_version, in_flight, unsettled, confirmed, comment, approver,
           shown=()):
    return decision.Facts(confirmed_names=shown, release=release, has_token=has_token, dev_commit=dev_commit, page_commit=page_commit, on_main=on_main, tags=tags,
                          named_tag=named_tag, asked_version=asked_version, in_flight=in_flight, unsettled=unsettled, confirmed=confirmed,
                          comment=comment, approver=approver)


def _press_locked(request, release, token: str, asked_version: str, page_commit: str, comment: str, confirmed: bool, name_asked: str,
                  shown: Tuple[str, ...] = ()) -> Outcome:
    project, store, services = request.project, request.store, request.app.services
    repo = next(one for one in project.registration.repos if one.name == release.repo)
    secrets = [token] + list(project.secrets.repo_tokens.values())
    host = services.githost_for(project, Deadline(READ_BUDGET_S, services.monotonic))
    _settle_left_behind(request, release, host)
    # 2. Read fresh: what dev and production run, the head of main, the commit's place on main, the tags.
    _read_statuses(request, repo)
    rows = store.load_statuses()
    dev = statuses.for_repo(repo, DEV, rows)
    dev_commit = dev.status.commit if dev.current and dev.status is not None else None
    head = host.branch_head(release.repo, releases.MAIN)
    on_main = host.on_branch(release.repo, dev_commit, releases.MAIN) if dev_commit else Answer(problem="dev's commit is not known")
    tag_list = host.tags(release.repo)
    tag_names = [(tag.name, tag.commit) for tag in tag_list.value] if tag_list.ok else None
    named = None
    if name_asked and tag_list.ok:
        one = host.tag(release.repo, name_asked)
        named = (one.value.tag.name, one.value.tag.commit) if one.ok and one.value.tag else None
        if not one.ok:
            tag_names = None            # whether the tag exists is not known, so nothing can be checked
    run = store.latest_run(repo.name, dev_commit) if dev_commit else None
    summary = {"failed": run.row.failed, "skipped": run.row.skipped} if run else None
    unsettled = decision.unsettled_now(release, summary, dev_commit, head.value if head.ok else None)
    # 3. Record the approval, before anything is sent.
    made = store.record_approval(tab=release.name, username=request.user, now=request.now, commit=dev_commit or page_commit[:64],
                                 version=asked_version[:40], tag_name=name_asked, comment=comment[:decision.COMMENT_MAX],
                                 unsettled=[one for one, _ in unsettled], overridden=[one for one, _ in unsettled if one in shown])
    # 4. Check, from those reads.
    flying = "" if made.stands else in_flight_words(store.release_in_flight(release.name))
    verdict = decision.decide(_facts(release, True, dev_commit, page_commit, on_main.value if on_main.ok else None, tag_names, named,
                                     asked_version, flying, unsettled, confirmed, comment, request.user, shown))
    if verdict.verdict == decision.REFUSE:
        if made.stands:
            store.set_release_state(made.id, follow.REFUSED, verdict.sentence, request.now)
        return Outcome("refused", verdict.sentence)
    if verdict.verdict == decision.CONFIRM:
        store.set_release_state(made.id, follow.REFUSED, "Not sent: asked to confirm what is unsettled. " + verdict.sentence, request.now)
        return Outcome("confirm", verdict.sentence, verdict.unsettled)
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
    if not answer.unknown:
        said = redact(answer.problem, secrets)
        store.set_release_state(made.id, follow.REFUSED, said, request.now)
        return Outcome("refused", "The git host refused to create %s, so nothing was made: %s" % (plan.name, said))
    # 7. The answer may be lost. Read the tag by name, with the read-only token, and never send the creation again.
    found = host.tag(release.repo, plan.name)
    if found.ok and found.value.tag is not None and found.value.tag.commit == plan.commit:
        store.set_release_state(made.id, follow.TAGGED, "The tag was made; the answer to the request was lost.", request.now, None, request.now)
        _follow(request)
        return Outcome("tagged", "Tagged %s at %s. The git host's answer was lost, and the tag is there. It is followed from here to production."
                       % (plan.name, plan.commit[:7]), tag=plan.name)
    if found.ok and found.value.tag is not None:
        reason = "A tag named %s exists on another commit, not the one approved. Look at the git host." % plan.name
        store.set_release_state(made.id, follow.REFUSED, reason, request.now)
        return Outcome("refused", reason)
    reason = ("It is not known whether %s was created: the git host did not give a usable answer%s. This tab is held, nothing "
              "will be sent again for this approval, and it settles at the next read." %
              (plan.name, "" if found.ok else " and the tag could not be read afterwards"))
    store.set_release_state(made.id, follow.UNCONFIRMED, redact(reason, secrets), request.now)
    _follow(request)
    return Outcome("unconfirmed", reason)


def _follow(request) -> None:
    request.app.refresher.read_behind(request.project, FOLLOW_STEPS)
