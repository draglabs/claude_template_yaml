# Runbook: a Paperclip account for one project, with its own key

For the Template Developer, or whoever administers the Paperclip server. It makes a
Paperclip user that is a member of one company and nothing else, and a board key for
it. The QA service reaches each project's board with such a key
([`qa-service.md`](../qa-service.md) §"A project's registration"), and a project's own
tooling can use it in place of an administrator's key.

Done twice by hand on 2026-12-03 (mossfilms, thankmu), then written as the script below.
**The script as one piece has not been run;** its steps are the ones that were.

## Why this way

- **A person-type user, not an agent's key.** An agent's key is refused the label list
  and a ticket's run list, and the QA view needs both.
- **Not the administrator's key.** That key is an instance admin and reaches every
  company. A service that faces the internet holds one company's key per project.
- **Two rows go straight into Paperclip's database.** With
  `PAPERCLIP_AUTH_DISABLE_SIGN_UP=true` no API call creates a user, and turning sign-up
  on needs a restart of the Paperclip container, which ends every running agent. Never
  restart it for this. Everything after those two rows uses Paperclip's own routes.

## Before you start

- The user's word, for this project, each time. It adds a user to a live board.
- Root on the Paperclip server, and the project's company id (`GET /api/companies`).
- A file on that server holding an admin's `PAPERCLIP_API_URL` and `PAPERCLIP_API_KEY`
  for that company. The housekeeping timer's file,
  `/etc/paperclip-housekeep-<project>.env`, is one.

## Do it

Copy the script to the server and run it there; it prints no secret.

```sh
scp docs/dev_framework/_stubs/scripts/paperclip_service_account.sh root@<paperclip server>:/root/
ssh root@<paperclip server> 'bash /root/paperclip_service_account.sh <project> <company-id>; rm -f /root/paperclip_service_account.sh'
```

What it does, in order:

1. Stops if a user `qa-service-<project>@<domain>` or the output file already exists.
2. Adds one row to `user` and one to `account` (provider `credential`), in one
   transaction. The password is random; its hash is Better Auth's own form: scrypt,
   N 16384, r 16, p 1, 64 bytes, with the salt's hex text as the salt, stored as
   `<salt hex>:<key hex>`.
3. Signs in as the new user through the API. A 200 here is the proof the hash is right.
4. With the admin's key, creates one invite for a human with the role `operator`; the
   new user accepts it; the admin approves if the board asks.
5. The new user creates its own board key (`POST /api/board-api-keys`). The key is shown
   once and goes to `/etc/qa-service/<project>.env`, root only, mode 600, beside the
   sign-in name and password.
6. Proves the reach: the key is not an instance admin, reads its company's tickets,
   labels, runs and agents, and gets 403 on every other company. Any other answer than
   403 and the script says to revoke the key.

## After

- **Test the writes** on a throwaway ticket before anything relies on the key: a
  comment, a ticket update, creating a ticket, and, for housekeeping, cancelling a run
  and waking an agent. The script tests none, since each would post on a real board.
  On ThankMu's board (2026-12-03) the `operator` role was refused none of them. Not
  tried with such a key: `paperclip_company.py sync`, `requalify`, instance-level calls.
- **Tell the project's Strategist where the file is,** never the values. It reads the
  file itself and routes the key through `env.yaml`.
- Comments posted with the key show as "QA service (<project>)". Whatever posts for a
  person says who in the comment's text, and **nothing may tell "the founder wrote
  this" from a comment's author id** once a project is on such a key.

## To remove

Not yet done on a real board; these are the calls it would take.

1. As the account (sign in with the file's password), `DELETE /api/board-api-keys/<id>`
   for each of its keys; `GET /api/board-api-keys` lists them.
2. As an admin, suspend or remove its membership of the company
   (`PATCH /api/companies/<id>/members/<member id>`).
3. Delete its `account` row, then its `user` row, by the sign-in name. Check first that
   nothing else refers to the user's id.
4. Delete `/etc/qa-service/<project>.env`, and the value wherever it was routed.

## What went wrong the first time

- The API base in the housekeeping file has no `/api`; the script adds it.
- A database call that reads standard input swallowed the rest of a script piped over
  ssh. The script is copied to the server and run from a file, with its own input
  closed.
- The first try created an invite before finding that sign-up was off. It was revoked.
  The script creates the user first, so no invite is left unused.
