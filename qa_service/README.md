# QA service

One service for every project's QA view, its harness record and its Release
Manager. What it does is specified in
[`docs/dev_framework/qa-service.md`](../docs/dev_framework/qa-service.md) and
[`docs/dev_framework/qa-view-build.md`](../docs/dev_framework/qa-view-build.md)
§"On a Paperclip board: by ticket"; why it exists is
[FWADR-048](../docs/dev_framework/adrs/fwadr-048-central-qa-service.md).

One process serves every registered project. It picks the project from the host
name of the request and from nothing else, signs a user in, and keeps one SQLite
file per project. It runs in one Docker container on the dev server, behind the
front door (Caddy), which has one site block per registered name.

This file is for two readers. The person who installs the service reads
**Install**, **Register a project** and **Add a user**. The person who builds a
project's side of it reads **What a project does on its side**. The rest says how
the service behaves, where it stops, and how it is built.

**What it does today:** the service reads its settings, loads each project's registration
and secrets, picks the project from the host name, signs a user in and keeps one SQLite file
per project. The signed-in view shows the header with the deployed commit, the tickets
waiting for the stakeholder (each with its identifier, its board project's name, its title and the `**What:**` paragraph
of its description; its round; the latest `## What to try`, in round two the `## Review` with it, both inside one fold that
starts closed; the notes already sent, his drafts, the note box and the buttons, all outside the fold), the tickets he has
pressed that have not come back (below), what was tested (the latest harness
run for the deployed commit), the flags, the New Ticket box and the planning tickets, and a footer. Its Release
row is a link to the Release Manager (see "The Release Manager"). A signed-in user whose username is in `pressers` writes drafts, sends them, presses QA complete, Accept,
Write the ticket and Cut the ticket, and opens a new planning ticket (below). The status page at `/status` shows what is
running where, `POST /api/status` takes a build's status and `POST /api/harness` a harness run (below). The view's header and flags read the same status.
`/settings` is the page where a project's pressers change its keys, tokens, facts and users (below).
For a project with a chat key, the view carries a chat bubble that answers simple questions about the board's tickets (see "The board chat").

| Address | What is there |
|---|---|
| `https://qa.<domain>/` | The QA view |
| `https://qa.<domain>/status` | What is on dev and what is live, per app |
| `https://qa.<domain>/harness/` | Every harness run for the project |
| `https://qa.<domain>/settings` | The project's keys, tokens, facts and users, for its pressers |
| `https://qa.<domain>/bubble.js` | The bubble a project includes |
| `/healthz` on any registered name | `{"ok": true}`, no sign-in |
| `https://qa.<domain>/release` | The Release Manager (see "The Release Manager") |

An unregistered host name gets a 404 with no body, for every address including `/healthz`.

## Install

The service is installed by hand, by working on the server directly and running it in
Docker. Nothing runs from a laptop and no CI does it (see "Limits and what is not built").

Needs: Docker on the server, the front door (a Caddy container) on a Docker network, and a
checkout of this repository. Nothing else is installed on the host.

The files this section uses are in this directory:

| File | What it is |
|---|---|
| [`Dockerfile`](Dockerfile) | The image: Python, the pinned packages, the service, its own non-root user |
| [`.dockerignore`](.dockerignore) | Keeps `tests/`, `examples/`, `qa/fakes/` (test support: nothing the service runs imports it) and this file out of the image |
| [`examples/docker-run.sh`](examples/docker-run.sh) | The run command |
| [`examples/project.example.json`](examples/project.example.json) | A complete registration, placeholders only |
| [`examples/secrets.example.json`](examples/secrets.example.json) | A complete secrets file, placeholders only |
| [`examples/Caddyfile.site`](examples/Caddyfile.site) | The front door's site block for one project |

### 1. Build the image

From the root of the checkout, on the server:

```
docker build --build-arg QA_FRAMEWORK_COMMIT="$(git rev-parse HEAD)" -t qa-service:latest qa_service
```

The last word, `qa_service`, is the build context. `QA_FRAMEWORK_COMMIT` is the template commit the image was built
from; it is optional, and the view's footer shows it beside the commit the board's agents were stamped with.

- The base image is `python:3.12-slim`, pinned by tag. To pin it by digest, run
  `docker buildx imagetools inspect python:3.12-slim`, copy the `Digest:` line, and write
  `FROM python:3.12-slim@sha256:<digest>` in the `Dockerfile`.
- The packages are the pins in [`requirements.txt`](requirements.txt) (see "Dependencies"), installed with `--no-cache-dir`.
- The image holds the `qa/` package and the `qa-service` and `qa-healthcheck` commands. It holds no secret, no
  registration and no data.
- The service runs as user `qa`, numeric id 10001 (`USER 10001:10001`), never as root.
- The image sets `QA_LISTEN=0.0.0.0:8080`, `QA_PROJECTS_DIR=/etc/qa-service/projects`,
  `QA_SECRETS_DIR=/etc/qa-service/secrets` and `QA_DATA_DIR=/var/lib/qa-service` (the settings of
  [`docs/dev_framework/qa-service.md`](../docs/dev_framework/qa-service.md) §"Settings"), so `docker run` needs no `-e`.
  Python output is unbuffered, so the log reaches `docker logs`.

To update the service: pull the new checkout, build again, remove the container and run it again (step 4). Nothing is lost:
the data is in the mounted directories. Read "Running it" first.

### 2. Prepare the host directories

The service uses three directories on the host. They must exist before the first start: it makes none of them.
All three are owned by id 10001, because the settings page rewrites the registration and the secrets files and the
service writes its SQLite files.

```
sudo mkdir -p /etc/qa-service/projects /etc/qa-service/secrets /var/lib/qa-service
sudo chown 10001:10001 /etc/qa-service/projects /etc/qa-service/secrets /var/lib/qa-service
sudo chmod 755 /etc/qa-service/projects
sudo chmod 700 /etc/qa-service/secrets /var/lib/qa-service
```

What the loader (`registry.check_private`, `Registry.load`) requires, and when:

| Path | Required |
|---|---|
| `QA_SECRETS_DIR` | A directory, owned by the service's user, with no group or other permission bit: mode 700 |
| `QA_DATA_DIR` | The same: a directory, owned by the service's user, mode 700 |
| each `<QA_SECRETS_DIR>/<project>.json` | A file, owned by the service's user, with no group or other permission bit: mode 600 |
| `QA_PROJECTS_DIR` | Readable by the service's user and holding at least one `*.json`. No mode is checked. It must be writable by that user: the settings page writes a temporary file beside the registration |
| each `<QA_PROJECTS_DIR>/<project>.json` | Readable by the service's user. No mode is checked; a change on the settings page keeps its mode |

The service refuses to start, with a sentence that names the path, when one of these is wrong or when no registration
file is there. It checks the secrets directory and file again on every request that reads a project's users, so
a `chmod` made later stops sign-in until it is put right.

### 3. Register the first project

The service does not start with no registration. Do steps 1 to 3 of "Register a project" below (the two files and the front
door), then come back and run it. The user is added after it runs (see "Add a user"); it starts with `"users": {}`.

### 4. Run it

```
FRONT_DOOR_NETWORK=<the front door's network> ./qa_service/examples/docker-run.sh
```

[`examples/docker-run.sh`](examples/docker-run.sh) is this command, with the network as the one thing to set:

```
docker run --detach \
  --name qa-service \
  --restart unless-stopped \
  --network "$FRONT_DOOR_NETWORK" \
  --memory 1g \
  --init \
  --user 10001:10001 \
  --read-only --tmpfs /tmp \
  --cap-drop ALL \
  --security-opt no-new-privileges \
  -v /etc/qa-service/projects:/etc/qa-service/projects \
  -v /etc/qa-service/secrets:/etc/qa-service/secrets \
  -v /var/lib/qa-service:/var/lib/qa-service \
  qa-service:latest
```

- `--restart unless-stopped`: Docker starts it again after a crash or a reboot, and not after you stop it.
- `--network`: the network the front door is on, so Caddy reaches the container by the name `qa-service`. To find it:
  `docker inspect <the Caddy container> --format '{{json .NetworkSettings.Networks}}'`. There is **no `-p`**: no port of
  the host is open for the service.
- `--memory 1g`: a sign-in uses about 128 MiB for the password hash (scrypt n=2^17), and the server runs eight requests at
  once (`THREADS = 8` in `qa/cli.py`) but at most two hashes (`signin.HASH_AT_ONCE`): about 256 MiB for hashes at most.
- `--init`: a small init is PID 1 and passes the stop signal on. The service sets no signal handler; without `--init`,
  `docker stop` took about 3 seconds in the check made for this file, with it 0.1 second.
- `--read-only`, `--tmpfs /tmp`: the service writes only to its three directories. It was run this way and worked: it
  serves, signs in, and the `user` command writes its file. The image sets `PYTHONDONTWRITEBYTECODE`, so no bytecode is
  written either.
- `--cap-drop ALL`, `--security-opt no-new-privileges`: nothing the service does needs a capability.
- The three `-v` mounts are all of the host the container sees.

A hand edit of a registration file is read only when the service starts: `docker restart qa-service`.

### 5. The front door

Each registered project gets one site block in the front door's Caddyfile, for its one name. The service writes no
front-door file: adding a project is adding its block by hand and reloading Caddy. [`examples/Caddyfile.site`](examples/Caddyfile.site):

```
qa.example.test {
	reverse_proxy qa-service:8080
}
```

- Where the front door is a shared Caddy container whose Caddyfile is one file mounted into it, write that file in place (edit it,
  or append to it, so it keeps its inode). A rename, which many editors and `install` and `mv` do, leaves the container reading the
  old file. Then reload Caddy.
- The service picks the project from the Host header and from nothing else. Caddy passes the Host header as the client sent
  it. Do not add `header_up Host`, a rewrite, a `handle_path` or a path prefix.
- `qa-service` is the container's name, reached on the shared network.
- DNS for the name must point at the server before Caddy can get its certificate. The Release Manager is at `/release` on that same name: it has no record or block of its own.
- Reload Caddy the way that install does, for instance `docker exec <the Caddy container> caddy reload --config /etc/caddy/Caddyfile`.
- This Caddy has no rate-limit module. See "Limits and what is not built" for what limits sign-in tries instead and what does not.

### 6. Check it

From a second container on the same network (no port is published, so the host cannot reach it):

```
docker run --rm --network <the front door's network> curlimages/curl -s -i -H 'Host: qa.<domain>' http://qa-service:8080/healthz
```

- That answers `200` and `{"ok": true}`. The same call with a host name that is not registered answers an empty `404`.
- `docker inspect qa-service --format '{{.State.Health.Status}}'` says `healthy` after the first check (the check runs
  every 30 seconds; it reads `starting` until the first answer, which came about 7 seconds after start in the check made for
  this file).
- `docker exec qa-service id` says `uid=10001(qa)`.
- `docker logs qa-service` shows the `waitress` start line and one line for each request to a registered host name: host, method, path and status.
  A request to an unregistered name is not logged. Nothing a person typed is in it.
- Through the front door: `curl -s https://qa.<domain>/healthz`.

**The health check** is `qa-healthcheck` (`bin/qa-healthcheck`). The service answers a host name it does not know with an empty
404, `/healthz` included, so a check that sends no registered name would always fail. The command reads each `qa_host` from the
registration files and asks `/healthz` as that name, and is healthy when one answers 200. The service does not start with no
registration, so there is no state where it runs with no name to ask. A hand-edited `qa_host` that the service has not read
yet (it is read at start) makes the check fail until the restart.

## Running it

- **A file the loader refuses stops the whole service.** One bad registration or secrets file, a wrong owner or mode, or a
  missing directory stops every project. With `--restart unless-stopped` Docker then starts it again and again. Read why with
  `docker logs qa-service`: the last line names the path.
- **Edit as the service's user.** A secrets file made or replaced by root (a hand edit with an editor that replaces the file) is
  owned by root, and the service refuses it. A registration file is not checked for its owner or mode, so a root-owned registration
  still loads. After a hand edit run `sudo chown 10001:10001 <file>` and, on a secrets file, `sudo chmod 600` (644 on a registration),
  then `docker restart qa-service`.
- **The store migrates itself.** The SQLite file of each project gets new columns when it is opened (`store.py`), so an image
  update needs no step of yours. Copy the data directory before one, because a migration is not undone.
- **Backup.** Stop the container and copy the three directories, or, with it running, copy each project's `.sqlite3` file with its
  `-wal` and `-shm` files (the store is in WAL mode); a copy of the `.sqlite3` file alone can miss recent changes.
- **The log.** The health check calls `/healthz` every 30 seconds, so there is a log line every 30 seconds for it.
- **The framework commit** is the checkout's `HEAD` at build, whether or not the checkout has uncommitted changes. Build from a
  clean checkout.

## Register a project

A project is two files, named for it, and one name in the front door.

1. Copy the two examples to working files, from the root of the checkout, and edit them. Replace every `example.test` name and
   every `REPLACE-...` value. The file name is the project name, lower case, and the registration's `project` key must be the same.

   ```
   umask 077
   cp qa_service/examples/project.example.json project.json
   cp qa_service/examples/secrets.example.json secrets.json
   ```

   `umask 077` (it stays set in that shell) makes the copies readable by you alone: `secrets.json` holds real values from the time you
   fill it in until step 2 removes it.

2. Install them with the owner and mode the loader needs, then delete the working copy of the secrets:

   ```
   sudo install -o 10001 -g 10001 -m 644 project.json /etc/qa-service/projects/<project>.json
   sudo install -o 10001 -g 10001 -m 600 secrets.json /etc/qa-service/secrets/<project>.json
   rm project.json secrets.json
   ```

3. Add the project's site block to the front door and point DNS for `qa.<domain>` at the server
   (Install, step 5). A Caddyfile mounted into the Caddy container as one file is written in place, never replaced by a rename.
4. Start the service (Install, step 4) or, if it is running, restart it: `docker restart qa-service`.
   **A hand edit of a registration or secrets file is read only when the service starts.** The settings page, and the `user`
   command, take effect on the next request, with no restart. (The service reads each project's users from its secrets file
   on every request that needs them.)
5. Add a user (next section). The container must be running for the command, and no restart follows it.
6. Give the project its side (the section after next).

### The registration file

`<QA_PROJECTS_DIR>/<project>.json`: facts and no code. The example file holds every key. An unknown key is refused, a missing
required key is refused, and a fault names the file and the key and quotes no value. One exception: the key that
earlier versions used for a separate Release Manager host name still loads. It is ignored, and one line in the log at load says so;
the name it held is not registered and answers 404 like any other. Take the key out of the file when convenient.

| Key | Required | What it is |
|---|---|---|
| `project` | yes | The lower-case name, the same as the file name: a letter or digit, then letters, digits and `-`, 63 characters at most |
| `qa_host` | yes | The project's one host name: lower case, no port. No other project may claim it. The Release Manager is the path `/release` on it |
| `dev_origins` | yes | A list of the project's dev addresses that may frame the view and whose pages carry the bubble. Each is `https://host` or `https://host:port`; they go into the `frame-ancestors` policy as written. May be empty, and then nothing may frame the view |
| `board` | yes | An object with `base_url`, `company`, `ticket_prefix`, `planning_project` and no other key |
| `git_api_url` | yes | The git host's API root, `https` (for GitLab, `https://<host>/api/v4`) |
| `repos` | yes | A list of at least one repo (below) |
| `pressers` | yes | The list of usernames that may press and open the settings page. May be empty, and then no one can |
| `releases` | yes | A list of release objects, one tab each (see "The Release Manager"). `[]` for none |
| `harness_webhook` | no | What Run it again calls (below) |
| `links` | no | The bubble's slots; see "The bubble" |
| `look` | no | A JSON object. Kept; no page reads it yet |

The formats inside:

- `board`: `base_url`, `company`, `ticket_prefix`, `planning_project`.
- `board.company` is the company's id: it is the one in the board's paths and the one
  the key must reach.
- `git_api_url`: the git host's API root, `https` (for GitLab, `https://<host>/api/v4`).
  Required: any repo can be compared once its dev and live commits are known.
- `repos`: a list of at least one, each `name`, `git_project`, `board_project` (the name of the
  board project its tickets are in), and optionally `dev_status_url` and `prod_status_url`.
  Two repos may not share a name. A thing with no running site leaves its addresses out and
  its build posts instead. Any other key is refused.
- Every address a key is sent to is `https` with a host and no user name or password in it:
  `board.base_url`, `git_api_url`, `dev_status_url`, `prod_status_url`. Plain `http` is refused at load.
- `releases`: a list of at most 20 objects, each `name`, `repo`, `tag_form`, `recipe`, `unsettled` and optionally `flags` (see "The Release Manager"). An unknown key, an unknown recipe, an unknown unsettled name, a repo that is not registered and a tag form that does not make a valid git tag name are each refused, at load and on the settings page, with the same sentence.
- `dev_origins` entries must be `https://host` or `https://host:port`; they go
  into the `frame-ancestors` policy as written.
- **Addresses that are not public names are refused,** by the loader and so by the settings page: a `board.base_url`,
  `git_api_url`, status address or `harness_webhook` whose host is an IP address (v4 or v6), `localhost`, a name
  with no dot, a name ending in a number, and any host that is not plain letters, digits, dots and hyphens (a `%` escape, a bracket, a backslash, an underscore) or any address with port 0. The rule reads the address as written: a public-looking name that resolves to an internal address is not caught, because the service makes no lookup when it validates. A status address that is refused says only that it did not answer, or
  that it answered but not in the status shape: no status code, no timing.
- **`look` and `releases` are bounded:** plain JSON no deeper than 8 levels and under 16,000 characters, with no `NaN`
  or `Infinity`. The loader checks it too, so a file that holds more is refused at start with a sentence.

### The secrets file

`<QA_SECRETS_DIR>/<project>.json`, owned by 10001, mode 600. Nothing in it is logged, shown on a page or returned by a call.
Every key is required except `release_tokens` and `qa_chatbot_api_key_anthropic`.

| Key | What it is |
|---|---|
| `board_key` | The key the service reads and writes the board with. A person's key, a user made for the view, never an agent's (see "Notes and presses") |
| `repo_tokens` | An object: one read-only git token for each repo's `name`, and no other name |
| `app_token` | The token the service sends to the app's two status addresses |
| `harness_token` | The project's token: its build and its harness job call `POST /api/status` and `POST /api/harness` with it. Make one with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`, or let the settings page make a new one (shown once) |
| `release_tokens` | Optional. An object: the release token of a repo's `name`, and no other name. It may create that repo's release tag and do nothing else; the service never uses it to read. A repo with none has no release button |
| `webhook_secrets` | An object, name to secret. `harness` signs Run it again's call; a secret of fewer than 16 characters (`SECRET_MIN`) is never used |
| `users` | An object, username to password hash. Start with `{}` and add users with the command: the example ships no hash |
| `qa_chatbot_api_key_anthropic` | Optional. The project's own Anthropic key for the board chat (see "The board chat"). Without it the chat is not drawn. Set it on the settings page, where it is tried first |

The hash reads `scrypt$n$r$p$<salt>$<digest>`, both base64. New hashes use n=2^17, r=8, p=1
(128 MiB and a fraction of a second a try). At most two hashes run at once
(`HASH_AT_ONCE`), whatever the number of server threads, so sign-ins need at
most about a quarter of a gigabyte; a third sign-in at that moment waits up to
5 seconds for a slot, then is told to try again, not counted as a try. The service refuses to start, and the user command refuses to
write, when any stored hash has n below 2^14, and refuses any above the ceilings
(n 2^20, r 32, p 16). Raising the default later needs no migration: the
parameters are in each hash.

**The public-name rule** is in the list above: every address the service sends a key to must be a public-style name.
A project on local dev slots, whose names are IP addresses, `localhost` or single words, cannot register a status address.

**What the settings page can do instead of a hand edit:** change every key above except `project`, `qa_host`,
`board.company` and `dev_origins` (see "The settings page"), and all of the secrets, which it never shows.

## Add a user

A user belongs to one project: the same username on another project is another user. Run the command in the container, as
the container's own user, so the file keeps its owner and mode:

```
docker exec -it qa-service qa-service user <project> <username>
```

At a terminal it asks for the password twice, without echo. To give it on standard input instead (one line, never an argument):

```
printf '%s\n' "$PASSWORD" | docker exec -i qa-service qa-service user <project> <username>
```

- The username is up to 64 letters, digits and the characters `.` `_` `@` `+` `-`, and it is lower-cased. The password is at least
  12 characters (`signin.MIN_PASSWORD_LENGTH`). The command prints `Set the password of <username> on <project>.` and never the
  password.
- It adds the user, or sets a new password for one that exists. It rewrites `<QA_SECRETS_DIR>/<project>.json` whole and keeps it
  mode 600. The running service reads a project's users from that file on every request that needs a user, so a change needs no
  restart. Changing a password, or removing a user, ends that user's sessions at the next request.
- A stale `<project>.json.new` left by a killed run is named in an error and has to be removed by hand. Two runs at once can lose
  one of the two changes, so run it one at a time (it does not take the settings page's lock either).
- **Pressers.** A username that may press must be in the registration's `pressers`. Put the first presser's username there when
  you register the project, then run the command for that name. A presser who is already a user can add and remove users, set
  passwords and change `pressers` on the settings page.
- Five wrong passwords for a username lock it for fifteen minutes (`LOCK_AFTER_FAILURES`, `LOCK_SECONDS`). A session lasts 30 days.

**Recovery when the only presser is locked out.** If the only presser can no longer sign in, the server administrator runs
`qa-service user <project> <username>` in the container (adds the user or sets a password); the running service reads that on the
next request. If the username is not in `pressers`, the administrator adds it to `pressers` in
`<QA_PROJECTS_DIR>/<project>.json` and restarts the service: the registration is read only when the service
starts, so a hand edit of that file (this one, or any other fact) is not seen until the restart.

The two commands of the image:

```
qa-service serve                      # bind QA_LISTEN and serve every registered project (the container does this)
qa-service user <project> <username>  # add a user or change a password
```

## What a project does on its side

The specification's list ([`docs/dev_framework/qa-service.md`](../docs/dev_framework/qa-service.md) §"What a project provides"),
each with its contract.

### 1. The bubble include

One line in the app's outermost layout, rendered only when `QA_VIEW` is `on`:

```
<script src="https://qa.<domain>/bubble.js" defer></script>
```

Without script the layout renders a plain link to `https://qa.<domain>/`. The page draws the bubble only when `location.origin` is
in the registration's `dev_origins`. What the bubble does is under "The bubble".

### 2. Its content-security policy, where it has one

The dev site may load script from and frame the QA address, on dev only: `script-src` and `frame-src` for
`https://qa.<domain>`, nothing else. No `connect-src` is needed: the script fetches nothing.

### 3. One status per app and environment

Either the app answers a status call, or, for a thing with no running site, its build posts the same JSON.

**The status call.** The service does a `GET` of the app's `dev_status_url` or `prod_status_url` with
`Authorization: Bearer <the app token>`. On dev the login lets this one path through with that token; production answers behind
the same token. The answer is the status shape below.

- **The status shape** is the specification's: `app`, `environment`, `commit` (a full sha),
  `committed_at` and `deployed_at` (times), `version` (a tag on production, null on dev) and
  `flags` (a list on dev, null or absent on production). An answer that names another `app` or
  `environment` than was asked is a fault shown in words, not a status. A time that cannot be
  read is a fault, so the rule for accepted tickets (see "What is running where") never meets one.
- **`POST /api/status`** is called by a project's build, not a browser. It is on `qa_host` only.
  It takes the same JSON with `Authorization: Bearer <the project's harness_token>` and is exempt
  from the browser's Origin and form-token check; that exemption is the named set `API_ROUTES`
  in `wsgi.py`, and each path in it is refused without the token (401, `WWW-Authenticate: Bearer`).
  The project is the host's, so another project's token is refused. An app that is not registered
  is refused (404); a body that is not the shape, or whose bytes are not UTF-8, is refused (400); a body over 64 kB is refused
  (413). Every answer is JSON, `{"error": "..."}` on a refusal, and the token is never in one.
  The latest status per app and environment is kept. Fields beyond the fixed shape are ignored. A
  body nested too deeply to read is "not JSON", like any other, in every JSON read the service makes.

**Posting it.** An app with no site leaves its two addresses out of the registration and its build posts the status to
`POST https://qa.<domain>/api/status` with `Authorization: Bearer <the project's harness_token>` as above.

### 4. Its harness result, posted after every dev deploy

The project's job posts to `https://qa.<domain>/api/harness` with `Authorization: Bearer <the project's harness_token>`.

- **`POST /api/harness`** is called by a project's job, not a browser. It is in `API_ROUTES` beside
  `/api/status` and is handled the same way: on `qa_host` only, the project is the host's, `Authorization:
  Bearer <the project's harness_token>` is checked in constant time before the body is read (401 with
  `WWW-Authenticate: Bearer`; another project's token is refused), and every answer is JSON,
  `{"error": "..."}` on a refusal, with no token in it. A body over 1 MiB is 413; a body that is not JSON, is
  nested too deeply to read, holds half of a character or bytes that are not UTF-8 (see "Text from outside") or is the wrong shape is 400 with the reason in
  `error`; a GET is 405.
- **The format** is the specification's, with one addition, an optional `app`:

  ```json
  {"app": "web", "commit": "<full sha, lower case>", "run_url": "https://...", "started": "2026-12-03T07:00:00Z",
   "seconds": 212, "suites": [{"title": "Sign in", "cases": [
     {"title": "A wrong password is refused", "result": "passed"},
     {"title": "A right password signs in", "result": "failed", "reason": "the page stayed blank"},
     {"title": "A locked account says so", "result": "skipped", "reason": "no mail server on dev"}]}]}
  ```

  `commit` is a full id (40 or 64 hex digits, lower case). `run_url` is an https address with a public host
  name; it is kept as text, shown as a link that opens in a new tab with `rel="noopener noreferrer"` and never
  fetched. `started` is a time that exists (UTC when it has no offset; 31 February, 25 o'clock and an offset past +23:59 are
  refused) and not more than 5 minutes ahead of the service's clock (`START_SLACK_S`); `seconds` is a number from 0 to 30
  days. There is at least one suite; each suite has a non-empty title and at least one case; each case a
  non-empty title and a `result` that is exactly `passed`, `failed` or `skipped`. A `skipped` case must carry a
  non-empty `reason`; any other may. Titles and reasons are one line with no control character. The caps, as
  constants in `harness.py`: 100 suites, 1000 cases in all, 200 characters in a title, 500 in a reason, 2000 in
  `run_url`; a refusal says which was exceeded. The caps count characters and the body cap counts bytes, so a run
  of non-ASCII text can reach the 1 MiB body cap (413) before it reaches the case cap. Fields beyond these are ignored.
- **`app`** names a registered repo. It may be left out when the project has one app. With several, a missing
  `app` is a 400 that lists the names and an unknown one is a 404. The specification's format has no such field;
  this is the one addition to it.

### 5. Run it again: the webhook

An optional `harness_webhook` (an https address with a public name) in the registration and a webhook secret named `harness`
(16 characters or more) on the settings page make the Run it again button work. The project's job answers it, runs the tests and
posts them to `/api/harness`.

- **What the webhook is sent,** and what a project does on its side:

  ```
  POST <harness_webhook>
  Content-Type: application/json
  X-QA-Timestamp: <whole seconds since 1970, decimal digits>
  X-QA-Signature: sha256=<hex>

  {"project":"<project>","app":"<app>","commit":"<the deployed commit, or null>","asked_by":"<username>","asked_at":"2026-12-03T07:00:00Z"}
  ```

  The signature is `hex(HMAC-SHA256(secret, timestamp + "." + body))`, where `body` is the exact bytes received
  and `timestamp` is the `X-QA-Timestamp` value; the secret is the project's webhook secret named `harness`
  (settings page; every webhook secret is at least 16 characters). To verify, a project recomputes it over what it received, compares in constant time and
  refuses a timestamp older than a few minutes, so a captured call cannot be replayed later. The secret is in no
  body, address, log line or sentence. Any 2xx answer is "asked"; anything else is one sentence with the status
  number and no part of the response.

### 6. DNS, and the release tag

DNS: `qa.<domain>` points at the dev server. The specification also lists CI that deploys on a release tag
and protected release tags that only the service's release token may create. What the Release Manager needs on the git host is under "The Release Manager".

## How it behaves

### Text from outside

- **One rule, one function.** JSON's escapes can carry half of a character (a lone surrogate, `\ud800`), which no page, store or
  log line can hold. Every reader of an outside source passes the whole decoded answer or body, keys included, through
  `wellformed.well_formed` (`qa/wellformed.py`) before anything else sees it: a lone half becomes U+FFFD, and a pair split between
  two texts that were joined is one character again. A control character is kept and escaped where it is drawn. A body nested
  deeper than the walk goes (`json.loads` reads several thousand levels, the walk about a thousand) is refused as not JSON. The sources:
  - **the board** (`board_http`): every answer, and the words of a refused write;
  - **the git host** (`githost_http`): every read (the compare, the project, branches, refs, tags, pipelines, pull requests) and the
    tag write's answer and refusal;
  - **an app's status**, asked or posted (`appsite.parse_status`), so the view, the status page and every other page draw it;
  - **the chat model's answer** (`chat_flow`): each streamed piece. A piece that ends with the first half of a pair holds it back for
    the next, so a character split between two pieces comes through whole, in the stream and in the drawn answer; a half left at the
    end becomes U+FFFD;
  - **a harness post** is refused, not cleaned: one the cleaning would change anywhere, a key or a field the format ignores
    included, is 400 "The run was refused: the text at suites[0].cases[2].title is not well-formed: it holds half of a character (a
    lone surrogate)." (`wellformed.changed_at`; indexes count from 0; the sentence never repeats the text, beyond a key's name cut to
    40 characters), and nothing of it is kept;
  - **the harness webhook's answer** is never read, only its status, so there is nothing of it to clean;
  - **the conversation the chat page sends** (`chat.read_conversation`): it is JSON in a form field, so a message pasted with a text
    cut inside an emoji arrives as an escaped half. It is cleaned like an answer; uncleaned, the model's side could not send it.
  Form fields and query strings are decoded by the service with U+FFFD for bad bytes and hold no half.
- **A post is kept only as it was sent.** A harness post or a posted status whose bytes are not UTF-8 is never decoded with a
  replacement character: it is 400, "The run was refused: the text at suites[0].cases[2].title is not UTF-8." (or "The status was
  refused: ..."; "the body is not UTF-8" when the body is not JSON either, as one sent in UTF-16 is), and nothing of it is kept
  (`wellformed.undecodable_at`). Text that is UTF-8 is kept as sent, a U+FFFD the sender wrote included.
- **A body kept in the store before this rule is not kept.** The store holds JSON bodies written by `json.dumps`, in which a half
  an earlier version kept is an escape. Every reader of a kept body decodes it with `wellformed.as_kept`, which refuses one the
  cleaning would change, as it refuses one that is not JSON: it is not shown, its source is read again, and no page fails on it.
  What the page says meanwhile is what it says when nothing was read yet:
  - the board's list (`waiting.snapshot_of`): read again in the open that finds it, so the tickets are shown; with the board not
    answering, "The board cannot be reached, so the tickets waiting for you cannot be shown.";
  - a ticket's kept comments (`comment_reads.must_read`): read again at the next read of the board; the page is drawn from the list;
  - the Archive's list (`archive.Kept.from_json`): "The Archive is being read from the board. It is shown here when that read is
    done.", and it counts as never read, so the read behind that open is made (a failed try still waits its time);
  - the accepted tickets of the status page (`statuspage._kept_accepted`): "Not read yet: the board is asked for these tickets
    behind this page.";
  - the board's runs (`pressed.RunsRead.from_json`): a pressed ticket's section says where it is as with no run read; they are
    read at every read while a ticket is pressed;
  - a repo's pull requests (`pulls.from_json`): no link is drawn until the read behind the next open;
  - a release tab's facts (`release_read.Facts.from_json`): "Whether it is on main is not known yet." until the read behind the
    open.
  An app's kept status is the one kept body that is cleaned instead (`Status.from_json`): a posted status is not asked for again,
  so there is no source to read. A rundown and every other kept text is a text column, which cannot hold a half at all.
- **An identifier an address is built from is used only as it was sent** (`wellformed.usable_id`): non-empty text of at most 1000
  characters (`wellformed.ID_LONGEST`, checked before a character is read: a 3 MB id cost about 1.6 s of CPU per read in the scan;
  W-J11) the cleaning would not change, with no outer whitespace and no control character, and not `.` or `..`. A row whose identifier fails is
  dropped and the rest are kept. That is a board ticket row (its id, and its identifier when it is text: said as in "How the view
  reads") and a pull request (its branch, and its number, which must be a whole JSON number from 0, not a boolean and not text:
  `"7"` is not 7; nothing is said, and its link is missing). A dropped pull request still counts toward a full page. A label id
  goes only into a query value, percent-encoded, and is not checked; a flag's ticket is shown as text, not made a link. The 1000
  refuses nothing real: the board's ids are UUIDs (36 characters), its identifiers a prefix and a number, and a branch's every part
  is a file name to the git host (255 bytes on common file systems). An id longer than that was taken before W-J11 when it was
  otherwise clean; it is now dropped and counted as any other.
- **Every number a form or an address sends is read by one helper**, `wellformed.whole_number`: ASCII digits only (not
  `str.isdigit`, which takes `²` and `٠`), no sign, no leading zero, no longer than its highest value is written, within its range.
  Anything else is refused in words, each form its own way: a note's id (`note_id`, 1 to SQLite's largest row id) answers in the
  note's place, "That is not the number of a draft. Nothing was changed."; a harness run (`?run=`) says "There is no run with that
  number." on the harness page; the chat's daily ceiling keeps its 400 and sentence; the Archive's `shown` and `count` are 400 with a
  sentence; a settings row number in a field name that is not one names no row; the time in the sign-in form's cookie, which the
  browser sends back before anyone has signed in, makes the form one that is out of date (403). A `stay` is compared as text and
  never read as a number.
- **What it costs**, measured on the largest answer each reader takes (one core of the build machine; `json.loads` alone beside it):

  | Source and cap | Worst body | `json.loads` | the cleaning |
  |---|---|---|---|
  | board, git host, app status: 4 MB a read (`transport.MAX_BODY_BYTES`) | 1,000,000 empty strings | 0.015 s | 0.08 s |
  | the same | 400,000 one-character strings, each a lone half | 0.016 s | 0.22 s |
  | the same | 2,000 strings of 2,000 characters, each with one half | 0.005 s | 0.12 s |
  | the same | ordinary rows (13,000 strings of 60 characters) | 0.010 s | 0.02 s |
  | harness post: 1 MiB (`harness.BODY_MAX_BYTES`) | 262,000 empty strings (`changed_at` walks it all) | 0.004 s | 0.03 s |
  | status post: 64 kB | 16,000 empty strings | under 0.001 s | 0.002 s |
  | chat answer: `model.MAX_TOKENS` | 3,000 pieces, each holding half of a pair | | 0.004 s |

  A text that already encodes is passed after one encode and nothing else; a half is replaced by a regular expression rather than
  a codec's error handler, which is about three times faster on many short texts.

### How the view reads

- **One tab per board project.** The view's tickets are under a row of tabs, one for each board project that has a ticket on
  the page, by the project's name, with how many are waiting in it; the Planning project's tab is always shown and is last, and
  holds the planning tickets and the New Ticket box. The tab is in the address as a query parameter, `/?tab=<id>` (`/?frame=1&tab=<id>`
  in the bubble's panel), so a reload, a link and the redirect after a press, a note, Notify or the New Ticket box (no script)
  land on the tab they came from. Tabs go by the board's project id, not by name: an id is `p-` and the project's id, or
  `planning`, or `unknown` (a ticket with no project, or one whose project the board gave no name, in a tab that says "Project not
  known"); two projects with one name are two tabs, and a project named like Planning is not the Planning tab. A tab's count is the
  tickets waiting in it; a pressed ticket that has left the lists keeps its section and its tab and is not counted. With no tab
  asked for the view opens on the tab whose ticket has waited longest (W-J18: among the tabs whose count is not 0; with no round or
  planning ticket in them, the tab whose ticket he must answer has waited longest in its lane; with every count 0, as before: Planning when nothing waits); a `tab` that is not one of
  the page's is not an error, it opens that default. With only tickets he must answer waiting, the head says "No ticket carries
  fdr_qa_1 or fdr_qa_2." without "Nothing is waiting for you.". The value is only ever looked up among the page's own ids and is never echoed:
  every link and redirect is built from the service's id, URL-encoded. The tabs are plain links. Every tab's section is in the
  page (the others `hidden`), so with script a click only shows another panel and updates the address with `history.replaceState`:
  no request is made, the board is not read, and a note typed in another tab stays in its box. Without script the link is a
  page load, which draws from the kept list and schedules the one read behind it that any reload does. What was tested, the
  flags and the Release row are below the tabs. No project name is put in an address; every name is escaped where drawn.
- **From the kept list, with a read behind it.** The board's last list is kept in
  the project's SQLite file (`board_list`: the list as JSON, when it was read, and
  why the latest try failed, if it did). Opening the view draws the page from that
  list, says its age in words ("Read 5 minutes ago."), and schedules one read of
  the board off the request (a thread). One read at a time per project: an open
  while one is running schedules nothing. The list, the label ids and the project
  names it was read with outlive a restart. With no list kept, the first open reads
  the board in the request within 12 seconds, and if that fails shows the guide's
  sentence: the board cannot be reached, and a comment on the ticket itself still
  works. A read that fails behind a page leaves the list as it was and says, under
  the age, when it failed and what the board answered.
- **A floor under what a request can cost** (W-J8). A signed-in request that would have the board read (an open of the view, the
  status page, the harness page or the Release Manager; a section's ask, `GET /section`) is answered from what is kept, with its age
  in the words above, while a read of the same kind for the same project began within its floor. The floors are in `qa/fresh.py`
  with the other periods. **The lists** (`fresh.LISTS_FLOOR_S`, 10 seconds): each of the refresher's board steps `board`, `runs` and
  `accepted` (`fresh.FLOORED_STEPS`) is read for requests at most once in 10 seconds per project (the apps' status addresses are
  not the board, and a release followed from an open needs them as they are: they are asked at every open, as before). **One ticket**
  (`fresh.TICKET_FLOOR_S`, 5 seconds): a held or given-back press's ticket is read at most once in 5 seconds (kept on the press's
  row, below, so per ticket: two held presses of one project are each read at every ask of the held watch). Neither is longer
  than the shortest wait of `view.js`'s section watches (10 seconds between two asks of the held watch, 12 of the pending one;
  the held watch's first ask, 5 seconds), so the watch, one reader, still has a read at every ask and settles a held press when it
  did. Without them, W-H7's security review measured 100 asks for one section causing 194 board calls; with them, 2.
  - **Per project, not per person:** every user, tab and session of a project shares its floors; two projects never do. A
    signed-out request, or one for another project's host, reads nothing, as before.
  - **Claimed under the refresher's lock:** requests at the same instant, on any of the threads, claim one read; the others are
    answered at once from what is kept, and none waits for the read. After a restart the first open claims it, once. **A read that
    fails keeps its claim, the whole floor,** so a board that is down or slow is asked for requests once in 10 seconds and no more
    (measured on a try run: 1,240 opens in 32 seconds of a dead board, 4 tries). What that costs: when the board comes back, the
    first good list is on a page up to 10 seconds after the first open that could have read it (measured 9.8 seconds, opens every
    0.2; before the floor, about 1). A shorter claim for a failed read would bring the list back sooner by asking a struggling
    board more often, and was not chosen.
  - **Exempt:** a press (and Finish this press) reads the ticket and writes at once, inside a floor or not, and its own read of the
    ticket counts for that ticket's floor. One exception, below: a press refused a moment ago, pressed again. The service's own reads are not slowed: the open view's poll (one read a minute, W-H7),
    a release followed, the Archive's step (its own period) and the try harness's `read`. Their reads count for the floor.
  - **Nothing a person waits for is lost:** an event marks the project changed (`refresher.changed`), and a step last read before
    the latest change is read at the next request that asks for it, inside its floor or not; the floor holds again after that
    read. So the first open after his press, and the section watch's first ask after it, each have a read begun after the press.
    The events are of two kinds. **One that reached the board or settled a press lifts the floor every time:** a press that left a
    record (done or held), a finish after which Finish this press is no longer offered, a note sent (or that may have been), a
    settle of a held press, and a given-back press found landed (by a section's ask or by Notify). Each is a write a person sees
    on the ticket, or happens once per press. **A settle the service's own read makes counts too** (W-J9): the board step settling a
    held press (landed, given back, or its comment not on the ticket), the board step finding a given-back press landed after all, and
    the accepted read (or Notify's confirming read) upgrading a press (W-H16), so the next ask is not answered from lists older than
    the settle. It costs one read of the lists per settle, not a chain: the read it lets through finds nothing more to settle (a press
    settles once), and the ask after that is under the floor again. The bound: a press record is settled by the service's own reads
    at most three times in its life (the held press settled; a given-back one found landed late; one upgraded), each one read of the
    lists, and only a presser's press the board did not answer makes such a record (giving one back takes two minutes): a person who
    may only look can cause none, and a presser no more than three reads beside the one each of his presses already lifts (measured
    on a try run: 20 opens after each settle read the lists once, 20 more read nothing, three press-and-give-back rounds alike). **One that can be made again at once for nothing lifts it at most once in 10
    seconds** (`changed(..., free=True)`): a press that left the record as it was (the board refused the update, the ticket could
    not be read, a held press pressed again), a finish the board refused, a switch changed and a change on the settings page.
    Without that limit a presser posting one of these before each open read the lists at every open (measured: 20 posts and 20
    opens in 1.6 seconds, 19 reads of the lists; with it, 1).
  - **What a signed-in user can cost the board, at most, per project** (every user, tab and session together). In a minute: 6
    reads of the lists (`board`), 6 of the runs, 6 of the accepted tickets, and 12 of each held or given-back press's ticket; a
    presser repeating a free event, 6 more of each of the first three. In an hour, in calls:

    | Read | At most an hour | Calls each | With 3 tickets waiting, 1 pressed, 1 held |
    |---|---|---|---|
    | the lists | 360 (720 with free events) | 5 warm (who the key is, three label lists, the agents), 1 per ticket whose comments changed, 1 per held press | 360 x 6 = 2,160 |
    | the runs | 360 (720) | 1, and 1 per pressed ticket that has left the lists | 360 x 2 = 720 |
    | the accepted tickets (status page, Release Manager) | 360 (720) | 2 | 720 |
    | one held or given-back press's ticket | 720 per such press | 2 | 1,440 |
    | the lanes' open list and goals (W-J4) | 360 (720) | 2 | 720 (on the live board's 29 open tickets, about 55 MB) |

    So about 5,000 calls an hour (84 a minute) for a project in that state however many requests are made, and about 8,600 for a
    presser who also repeats a free event; besides them the poll's 60 reads an hour and one read of the lists and the runs per
    event of the first kind. A read on `/` there is 8 calls (the lists 5, the held press's comments 1, the runs 2). Measured on a
    try run with the standard data (5 tickets waiting, 2 planning, 1 pressed, 1 given back), every signed-in GET of the service
    asked in turn by a presser and a viewer of two projects for 60 seconds, about 3,400 requests a project: 52 and 55 board calls a
    project (4 reads of the lists: a read begins a little after its claim, so under load they are further apart than the floor);
    with a switch turned on and off between the presser's requests as well, 63 and 68. A viewer can post nothing that marks a
    change, and a signed-out or other-project request neither reads nor uses up a floor. **Not under a floor:** the apps' status
    addresses (not the board; asked at every open) and the git host's `release` and `follow` steps at a presser's open of
    `/release`; a press's own reads, which a presser pays for with the post (a press the board refuses is 3 or 4 board calls:
    the ticket, its comments, the update, and the agents or labels when the refusal dropped their ids; repeated, it is floored, below); Notify on an archived ticket
    (one read of the ticket a post). The pull requests' branch reads and the Archive are bounded by their own periods (10
    minutes; 5 minutes and the rundowns a person opened), as before.
- **A refused press repeated at once is answered from the last refusal** (W-J11). A press that left no record (the board refused
  its update, with no press recorded; or the press's own read of the ticket failed) is remembered per project, ticket and kind
  (`qa/refusals.py`), with what it answered and when. The same kind on the same ticket within 5 seconds (`fresh.REFUSED_FLOOR_S`,
  beside the other floors; 1 second with the try harness's short periods, and no setting makes it longer) is answered with that
  sentence and "The board refused QA complete on NTH-1 2 seconds ago, so this press did not ask it again; pressing again in 3
  seconds or more asks it." ("could not be read for QA complete on NTH-1" after a failed read; true for whoever presses, as it does
  not say whose press was refused), with no board call and no record, and marks no change (the lists' floor is not lifted). The 5
  seconds are counted from the last press that asked the board, never from one answered here, so nothing extends them. Checked under
  the ticket's lock, after every sentence a press says without the board (already pressed, out of date, not at that stage): two
  pressers at once share it, and a typed note is kept as a draft first, once, as for any press. Measured with the fake board, 20 refused
  presses in a burst: 60 board calls before, 3 after; 79 before and 7 after when the refusal is a 422, which drops the kept ids. On
  a try run (`--board http`, a 422 refusal), 20 clicks in a browser about 2.2 s apart (37 s): 8 updates, one a floor, where every
  click was one before; 20 posts at once after that: none.
  - **Never floored:** the first press of a kind on a ticket; another kind (Accept and Accept, keep the flag are two); another
    ticket; any press after the 5 seconds. A press that changes the round's record (it landed or is held, or it settled a held one)
    drops what is remembered for every kind of that round, so a refusal, then a press that lands by anyone, then a press is answered
    as today ("has already been pressed"), and Accept refused, then Accept, keep the flag held, then Accept is answered by the held
    press.
  - **A refusal over an id** (400, 404, 422: the label and agent ids are dropped so the next press looks them up) is remembered only
    when the press that got it looked up, itself, every id it sent (the agent it hands to and the label it adds: Write the ticket,
    Cut the ticket and Start send neither, so theirs is remembered at once); otherwise the next press, which looks them up, is
    another request and goes to the board. So with such a refusal the board is asked by the first press and the second, and the
    third is answered here; **in a browser by the first three**, and the fourth is answered here: the page's own read of the lists
    after the first refusal (once a lists' floor, 10 s) brings the dropped ids back, so the second press sends ids it did not look
    up and is not remembered either. The 5 seconds then run from the third, so a press 5 seconds after the first refusal is still
    answered here. Later, a press after the floor is remembered at once unless the lists were read since the last refusal (then one
    more reaches the board): at most one press a floor and one more a lists' read. The sentence it is answered with leaves out
    "looked up again at the next press": that press looks nothing up.
  - **Not floored, and not in W-J11:** a press the service refuses itself (`presses.decide`); a held press pressed again whose read
    of the ticket went well (its UNREAD, HOLD or LEFT answers are not remembered; one whose own read failed is, as any failed read,
    and the held watch still settles it under its own ticket floor; when that watch gives the press back inside the 5 seconds, the
    next press is still answered from the failed read until they are over); Finish this press, Notify, Save note, Run it again.
  - **In memory only:** lost at a restart (the next press asks the board). At most 1000 entries (`refusals.CAP`), each a key and a
    sentence of a few hundred characters (the board's own words are cut at 200, `board_http.BOARD_WORDS_MAX`): the oldest goes
    first, which is one past its floor when there is one; one dropped only means a board call. Only a signed-in presser's press on a
    ticket found in the page's own list, with the page's token, reaches it, so a viewer, a forged ticket name or another project's
    session makes none. What is replayed is what any presser of the project is shown for that refusal (the board's words and the
    service's own; no note, no name), escaped by the page as the first answer was.
- **As few calls as the board allows.** One refresh is: who the key is; the labels' ids
  (`fdr_qa_1`, `fdr_qa_2`, `lead_review`, `fdr_question`; not asked for when the store has them,
  and asked again only after an hour when one of the three lists came back empty with the kept ids or one is
  missing; `lead_review`, which this read does not need, is asked for by the status page's read at most once an
  hour); the tickets carrying each of the waiting labels and the planning label, side by
  side; then in one wave the newest 20 comments of each waiting and planning ticket that needs them read (below), the project names
  (only when a ticket names one not yet known, or the Planning project's id is not) and the agents (kept by name, with their ids).
  Three tickets cold: 9 calls; warm and nothing moved: 4 on a board with no `fdr_question` label. With the label and one planning
  ticket: 11 cold, 5 warm. The Archive (W-H11) adds nothing to it: its list is its own step, read only while an Archive is shown (see "The Archive").
- **A ticket's comments are read again only when they may have changed** (W-H7 fix 2, `qa/comment_reads.py`, kept per ticket in the
  store's `ticket_comments` with the row's `updatedAt` they were read at). A refresh reads them when the row's `updatedAt` is not that
  one (or the row has none), when the ticket has a press the board did not answer (W-H4 looks for the press's own comment there), when
  the ticket is new to the lists or came back to them, when its last read failed, and, as a safety net, once every 30 minutes
  (`comment_reads.SAFETY_S`) whatever, sooner by a share fixed per ticket (up to 15 minutes) so the tickets do not fall due together.
  Otherwise the comments kept are used, and the page is drawn from them exactly as from a read. **The one assumption:** a new comment
  moves its ticket's `updatedAt`. It rests on a read of a real board (2026-12-04): a new comment moved `updatedAt` on 251 of 251 tickets
  read (none had an `updatedAt` older than its newest comment; 90 within 2 seconds of it). Whether an EDITED or a DELETED comment moves it
  is not known: that is covered by the safety net alone, so such a change shows within 30 minutes. This applies to every refresh: an open
  of the view reads fewer comments behind it and draws the same page. The fake board moves a row's
  `updatedAt` by a millisecond for each change to its comments, the comment a press writes itself included, as the real board does.
  The reads for accepted tickets are not part of it (see "What is running where"). `updatedAt` decides here which comments are read
  again, and on the status page which accepted tickets changed after a deploy; it never says which stay a ticket is in (below).
- **A stay** (W-H10, `qa/stays.py`) is one spell of a ticket under one waiting label (`fdr_qa_1`, `fdr_qa_2`, `fdr_question`): it says
  which press belongs to which round of a ticket, so that one round is pressed once. **It rests on the service's own first sighting**:
  the first board read that lists the ticket carrying the label opens the stay, and its time (the service's clock, `began_at`) is the
  stay's identity. Nothing on the ticket moves it: not a comment, not the press's own comment, not a note, not an agent's reply. A press
  is recorded under it (`presses.since`), and a section shows a press as its own only when that press's `since` is the stay the list
  shows. Kept in the project's store (`stays`: ticket, label, `began_at`, `blocked`, `ended_at`, `updated`; one open stay per ticket and label, an
  ended one kept as history), so a restart changes nothing. **A stay ends** when the ticket is seen without the label:
  - a board read whose list of that label was read whole (a list too large to read fails the read, and the label list takes no limit) and
    does not list it. A list that came back empty ends nothing unless the read had the label's id from the board itself (a label made
    again on the board has a new id, and the kept one finds nothing until the ids are asked again); a read that finds any of the three
    lists empty asks the ids again once an hour (`LABELS_RECHECK_S`), so a stay whose ticket was the only one under its label, and
    left by another hand, ends within the hour whatever the other lists hold; a label whose list was not read (its id not known) ends
    nothing; a failed read ends nothing;
  - the board answering a press's update, which takes the label off; a press's or a finish's re-read, a settling read, a press's own
    fresh read, or the read of a pressed ticket that has left the lists (`Refresher._keep_runs`, at each refresh while its section
    stands), finding the label gone. The last is what ends the stay of a press whose comment landed alone and whose label the board
    took off later, when its list is then empty: without it the ticket, back for another round within the hour, would be shown as
    already pressed. The press's own comment with the label still on (the board still applying it) ends nothing, so Finish this
    press stays for that stay;
  - the board blocking it anew: the row's `blockedTransitionAt` is set and is not the one the stay was first seen with (board time
    compared with board time; a stay first seen with none ends at the first one set). A null one says nothing (the board nulls it when a
    comment wakes the holder). This is the only use of `blockedTransitionAt` in a stay's identity: it catches a ticket that left and came
    back between two reads when no press of this service took the label off. A ticket with no blocked time that leaves and comes back with
    no read in between, by someone else's hand, is one stay to the service.

  A ticket seen with the label after its stay ended is in a new stay, which began later. A read that began before a stay ended never
  opens one from what it listed (it is older than the end), and shows the ticket in the stay it was in; with 8 threads, one writer wins
  (one transaction per read, an open stay is never moved). **How long a ticket has waited**, shown as "Waiting N" and used for the order
  of the lists and the tab opened first, is from the board's `blockedTransitionAt` as the stay was first seen with it; with none, it is
  "Waiting at least N" from the row's `updatedAt` as it stood at the stay's first sighting (W-H12: kept with the stay as `updated`, never
  later than the sighting, so a later comment does not move it; a stay opened before W-H12 has none and counts from its first sighting;
  a bound under a minute, from a future, missing or unreadable `updatedAt`, reads "Waiting less than a minute", with no "at least").
  That is a duration for a person, never which stay it is. A kept list says each ticket's stay (`stay_began`); a
  list kept by a version before W-H10 says none and is no list: the first open reads the board in its request.
- **A store from before W-H10 is carried over** at its first read. It has no `stays`, and its presses carry the old `since`
  (`blockedTransitionAt`, else `updatedAt`, as read when pressed). The table is made when the store is opened, with every waiting label
  marked to be adopted (`stays_to_adopt`); the first read of each label opens a stay "now" for every ticket it lists and binds to it the
  presses of that ticket and round that belong to it: on a row with a blocked time, those recorded under that time; on a row with none,
  the newest, unless it fully landed (`done` with no comment-only state, or with the rest applied: the label went, so the one there now
  came back). A press of an earlier stay keeps its old `since`, which is before every stay, so the ticket is offered again. Presses of
  tickets no longer listed keep theirs: their sections stand as before, and a late landing of a given-back one is still found. Before
  upgrading a live store from before W-H10, list `presses where state='done' and comment_seen_at is not null and rest_at is null` for
  tickets now waiting, and supersede stale ones by hand.
- **The key is checked on every refresh, before anything else is read.** A key that
  reports more than one company, a company other than the registration's `board.company`
  (the company's id, as in the board's paths), or an instance admin is not used: the
  view says so in one sentence and the refresh stops after that one call. The refusal
  replaces any list kept before it.
- **Tickets are found by label, and the comments on them by a first line.** The one place that looks at a
  comment's author is the planning stage (see "Notes and presses"). A ticket whose identifier does not
  start with the registration's `board.ticket_prefix` and a dash is not shown. Every text the board sends is made well-formed as it
  is read (see "Text from outside"). **A ticket row whose id or identifier cannot be used** (an id that fails `wellformed.usable_id`,
  or an identifier that is text and fails it) is left out of the label lists, the accepted list
  and the Archive's closed list, and the rest of the list stays and presses. The waiting page says once "N tickets from the board could
  not be read." (`Snapshot.unreadable`, kept with the list, so the page and the open view's fragment say the same; it also counts a
  row with no identifier; a row whose identifier names another prefix, or one in two lists, is not counted twice or at all); the
  Archive says the same of its closed list (`archive.Kept.unreadable`); the accepted list drops it silently. The single-ticket read
  refuses such a row, so a press or a finish says "Nothing was sent: …" and sends nothing.
- **The board's framework commit** is the commit of the agents stamped last (`metadata.stamped_at`) among those that carry
  one (`metadata.framework_commit`). Agents stamped within `waiting.SYNC_WINDOW_S` (60 seconds) of the latest stamp are the
  sync; an agent with an earlier stamp, or with a commit and no stamp while another is stamped, was not in it: the footer names
  it as not in the last sync and does not count it. With no stamp on any, all count. Within the sync the commit is the one of
  the agent stamped last, by name among equals. An agent with no framework commit (not framework-managed, empty `metadata`) is
  ignored, and is no fault. The footer shows the commit beside `QA_FRAMEWORK_COMMIT`, both shortened, with "the board's agents
  may be behind this view", when they differ; it refuses nothing, and with no agent carrying one it says nothing about it.
- **The apps** are asked in the refresh behind the page. With no list of the board kept, the
  first open asks them in the request, within the same 12 seconds as the board. One GET of each
  registered `dev_status_url` and `prod_status_url`, with the app token. What an app
  answered, or why it did not, is kept in the project's SQLite file. The view's header and its
  flags section read that kept status, the same one the status page reads. An app that is not
  answering shows its commit as "not known" and says why; it never shows a guessed value.
- **The view's request reaches no git host.** Opening it makes no call to the git host and no call to the board for a ticket's
  branch; the status page's refresh reads the commit counts (below), and the view's refresh reads the pull requests (next item).
- **Each ticket links its pull requests, straight to the diff.** A ticket's section (waiting tickets and planning tickets) shows one
  link per pull request, "Pull request 12, open: the diff" (open, merged or closed), with its title and branch in small type and the
  age of the list ("Read 5 minutes ago."). It opens the diff in a new tab (`target="_blank"`, `rel="noopener noreferrer"`). With
  more than one registered repo the link names the repo. A ticket with no pull request shows nothing at all.
  - *Belonging.* A pull request belongs to a ticket when it is in one of the project's registered `repos` and its source branch
    equals the branch the board holds for the ticket (`currentExecutionWorkspace.branchName` of the single-ticket read; the
    list does not carry it) or begins with the ticket's identifier and a hyphen, both exactly as written: case-sensitive, no
    folding of case (`MOS-66` takes `MOS-66-x`, not `mos-66-x`), and the hyphen keeps `MOS-6` from `MOS-66-x`. A branch name that
    redaction of the project's secrets or the 200-character cut changed is marked where it is read, and the mark is kept with
    it; such a branch is never taken as equal to anything (only its beginning can match the identifier). The rule is
    `pulls.belongs`, with no I/O. Pull requests of a repo that is not registered are never asked for and never shown, the planning
    repo among them. The same pull request twice in a list is drawn once.
  - *What is asked of the git host, and how often.* One refresh step, `pulls`, behind the view's open (never in its request, never on
    the status page's). For each registered repo whose kept list is older than 10 minutes (a failed read: older than a minute): GitLab
    `GET <git_api_url>/projects/<quoted git_project>/merge_requests?state=all&order_by=updated_at&sort=desc&per_page=100&page=<n>` with
    the repo's read-only token in `PRIVATE-TOKEN`, newest first, page by page until a short page, **at most 5 pages: the newest 500
    pull requests**; a ticket whose pull request is older than that shows none. So with the host answering, at most 5 calls per repo per 10 minutes, however
    often the view is opened and however many tickets it holds; with the host failing, one try per repo per minute (the first page
    fails, so one call), until it answers. A GitLab `merged` or `closed` is that; `opened` and `locked` are open;
    a row whose number or branch cannot be used is left out (see "Text from outside"); any other row that is not whole, or has any
    other state, makes the whole read a failed one. The diff address is the row's `web_url` plus
    `/diffs`; the host-specific shaping lives in `HttpGitHost`, and only GitLab is supported (`GitHost.pull_requests`).
  - *And of the board.* Only when some repo has a pull request: one read of the single ticket (`GET issues/<id>`) for each waiting and
    planning ticket whose kept branch is older than 10 minutes (a failed read: a minute), side by side, at most six at a time, behind
    the page. Nothing is added to the request or to the board refresh above, whose call counts stand. The kept branch of a ticket
    that left the lists is dropped.
  - *Kept in the project's SQLite file* (`repo_pulls`, `ticket_branches`). A read that fails (host silent, refusing, or answering
    something that is not a list of pull requests) leaves the last list as it was; the page shows it with its age and says
    nothing of the failure. Never read and the host down: nothing is drawn. A first open with no list of tickets kept reads the pull
    requests on the open after it.
  - *Safety.* A title, a branch and an address from the git host is escaped by the one Jinja2 environment. A link is drawn only when
    its address is https on the origin of the registered `git_api_url` (the same check as a pipeline's link) and has no query or fragment (not even an empty one) and a path ending in `/diffs`, checked again when the page is drawn; anything else draws no link and no row. What the host says is redacted of every secret of the project before it
    is cut, kept or shown, and the token goes only to the registered git address.
- **The link back to the site** is the first of the registration's `dev_origins`.

### Notes and presses

- **The board key is a person's key,** a user made for the view, never an agent's: the service tells the stakeholder's
  comments from the agents' by author, and a key that is an agent's would make the service's own `Write the ticket` an
  agent's comment.
- **Addresses added:** `POST /note`, `POST /notify`, `POST /press`. Each goes through the same gate as every form post
  (the session's form token, the Origin, a signed-in user), then a second one: the username must be in the registration's
  `pressers`, else 403 with one sentence and nothing is read or written. None is in the bearer-token set. Presses made
  inside the overlay are accepted by design: the project's `dev_origins` are trusted to frame the view, and nothing else
  may frame it.
- **A removed user's drafts** (unsent and held) are deleted when the user is removed on the settings page, so they do not
  come back if the name is added again.
- **A draft** is a row in the project's SQLite file under the signed-in user, for one ticket and round (or for the
  New Ticket box). The user sees, changes, deletes and sends only their own. Saving writes nothing to the board.
  A note is at most 8000 characters.
- **Notify the team** posts the user's drafts for that section as ONE comment, first line `QA notes`, and removes exactly
  those drafts, only when the board accepted the comment. Refused, the drafts stay and the sentence says what the board
  answered. With no draft there is no button, and a forged post posts nothing. For the New Ticket box it creates one ticket
  in the registration's `board.planning_project` for `FW_Strategist` (the project's id and the agent's id are looked up by
  name), its description starting `New ticket`, its title the first line of the first draft.
- **A typed note is sent once (W-J17).** A note typed in the box with Notify the team (every section that sends one: a waiting or
  planning section, a team round, the Archive's Send to team, the notes on tickets no longer waiting) whose text, as it is posted (line
  ends made `\n`, outer blanks trimmed), equals one this service is sending, sent, or holds as may have been sent on that ticket, by any
  presser, less than `fresh.NOTE_ONCE_S` (60 s) ago is refused: nothing is posted and nothing new is saved (as "already saved as a
  draft": the same words are on the ticket, on their way, or held), and the answer says which, with when ("This note was already sent
  to NTH-1 12 seconds ago, so it was not sent again and nothing new was saved."; "...is on its way to..."; "The same note is held:
  ... use Send again or Discard these notes."; another presser's held note: "...by another presser..."). It is decided in Notify's
  own claim (`store.claim_notes`, one transaction): the claim records each text it takes as being sent (`note_sends`: ticket, a sha256
  of the text, never the text, who, the claim, when) before the board is called, so the second of two posts at once finds the first's
  record. Board took it: recorded sent, at the answer. Board refused it, or this service failed before it answered: the record goes
  with the claim, and the same text can be sent at once. No answer: recorded held; Send again replaces it, Discard these notes deletes
  it. Every record is pruned at the next claim once past the minute, one still on its way too (a send is on its way for one call of the
  board, 5 s: one recorded so for a minute lost its request, when this service failed after the board answered and could not record
  it); a record left on its way by a stopped process is held at the next open; one recorded sent is never made held by a later failure
  of this service. After the minute, or for a different text, a note is sent as
  before; a saved draft is never refused (it is consumed by its send), and the same words saved and typed are one note in one comment.
  A replay whose send moved the ticket out of its section (a held closed ticket reopened by the comment leaves the Archive; a team
  ticket leaves its round) is answered the same, before any draft is kept (read only: nothing is sent on that path). The New Ticket
  box is under the rule per person (no ticket yet: the record is kept under that person's box, `store.once_ticket`): the same words
  typed there twice within the minute, ten at once or a replay, open one ticket, and the answer says "This note was already sent to
  the team as a new ticket 12 seconds ago..."; another presser's same words open their own. **A press's note is under the rule
  too (W-J20)**: a press's claim records the notes it takes as Notify's does (`store.claim_notes`), so a note sent with QA complete or
  Accept and typed into Notify within the minute is refused, and the reverse. A press itself is never refused by the rule: it goes
  without a typed note already sent, on its way or held for that ticket, and its one answer says both ("QA complete posted on NTH-1. ...
  What you typed in the box did not go with it. This note was already sent to NTH-1 12 seconds ago, ..."). Each outcome of the press
  settles its record: landed, sent; refused, freed; held, held under the press (`store.ride_claim`, "This note went to NTH-1 N seconds
  ago with a press the board has not answered yet, ..."), until the press settles (`settle.apply`): landed with its comment, sent;
  landed with its comment not to be looked for, held for Send again or Discard; not landed, freed. When he has
  other saved drafts in the section, they are sent as one comment without the typed words (a saved draft of the same words stays his
  draft), and the one answer says both: the result for the drafts, then "What you typed in the box was not one of them." and the
  sentence above. A draft saved and then sent with an empty box is never refused, whatever was sent before.
- **The first lines** are alone on the first line: `QA notes`, `QA complete`, `Accept`, `Accept, keep the flag`,
  `Write the ticket`, `Cut the ticket`. Under it his drafts, every line quoted (`> `), so a line of his starting `#`
  stays his line. Then two closing lines: `By: <username>` and `Deployed commit: <sha>`. When a dev status is not
  the app's present word (never asked, not answering, nothing posted) the second line is `deployed commit not known`
  and the press still works; an old commit is never written as if it were deployed. With several apps, each app has its
  own line (`<name>: <sha>` or `<name>: deployed commit not known`) in the registration's order. The press record keeps the
  commit empty when it was not known.
- **A press is one update.** QA complete clears `fdr_qa_1`, assigns `FW_Refactor_Developer`, status `in_progress`.
  Accept (and Accept, keep the flag, by the tick) removes `fdr_qa_2`, adds `lead_review`, assigns `FW_Paperclip_Lead`,
  `in_progress`. Write the ticket and Cut the ticket remove `fdr_question`, set `in_progress` and name the ticket's
  present assignee again (the board refuses `in_progress` with no assignee in the same update; `HttpBoard.update_issue`
  refuses to send one, and a planning ticket whose fresh read carries none is refused in one sentence). The comment travels
  in that one update, so a press that reassigns wakes only the new holder. The labels sent are the whole set of the ticket as
  read fresh, minus the one removed, plus the one added. The service sets no status but `in_progress` on an update, and `todo` on a new ticket.
- **What is typed goes with the press.** One form holds the note box and the buttons: Save note, Notify the team and the
  press each name where they post (`formaction`). Whatever is typed is first kept as a draft, so a press, a Notify or a
  refusal never drops it. The controls have no name that a form's own properties have (`action`, `method`, `id`, `name`,
  `target`, `submit`): the script reads the form's `action` attribute, never the property.
- **Before a press:** the ticket is read fresh (one read). It must still carry the label of that round. The label and
  agent ids come from the kept list (`labels`, `agents`), asked of the board only when a name is missing, and never
  configured. A label or agent still missing refuses the press whole: one sentence that the board is behind the framework
  and needs a sync, naming what is missing, and nothing is posted.
- **One press at a time per ticket, and one per round.** A lock per project and ticket is held from the fresh read to the
  record (the service is one process); a request that cannot get it within 5 seconds answers one sentence and sends nothing.
  The press record (`presses`: who, when, ticket, round, `since` (the stay it was pressed in, above), commit, what the board answered, a
  state, the drafts it carried) has a unique index on (ticket, round) over every record that is not `superseded`, so the rule does not
  depend on the stay at all. States:
  - `inflight`: written before the update is sent;
  - `done`: the board answered, or a read found the press's own comment on the ticket (W-H15: the label gone alone is not enough), or a
    read with the ticket in hand found it standing as the press sets it without that comment (W-H16: `unsent_at` kept, its notes his
    unsent drafts again, and its section does not say they did not go with a press);
  - `unconfirmed`: the board did not answer and it is not known whether the press landed. The row keeps when the service stopped waiting
    (`gave_up_at`), what is known (`answer`: the call, and the board's status or "no answer after N s"), and the lines its comment ends with
    (`closing`: the "By" line and the commit line(s), no note text);
  - `superseded`: a `done` press that the ticket has since come back from, or a held press whose button was given back (`given_back_at`),
    or one whose comment did not reach the ticket though the label went (`given_back_at` and `unsent_at`): history, still counted.
  How a press ended is a code on the record (`outcome`, W-J2: one list, `presses.OUTCOMES`), written by the store call that records it;
  every rule that tells presses apart by how they ended reads the code, and `answer` keeps its words for the log. A store written before
  the code is carried over when it is opened, once for each row with none, by the sentence its answer ends with
  (`presses.carried_over`); a row whose answer matches none is `unknown`, which no rule takes, as before; nothing else of a row changes.
  The board answers an update with the whole ticket, of which 2000 characters are kept: an answer that long, begun with `{`, that does
  not parse is the board's answer cut there, and landed (W-J2 fix 1, with the 3 December sentence "the board's answer was lost; the
  ticket no longer carried <label>", the label gone). A row already carried as `unknown` is carried again at each open by the same rule,
  and written only when it now has a code.
  A row with no code while the store is open (an earlier version wrote it: a restart that overlapped a shutdown, a rollback) is read as
  the code its answer carries, and written at the next open. What that cannot mend is a row that HAS a code and whose answer an earlier
  version then changed (it does not know the column): after running an earlier version on a store, empty the column before this one
  starts again (`update presses set outcome = null`), and the open carries every row over from its answer.
  A refused update takes the record back, so it can be pressed again. Before any board call, a `done` record of the stay the kept
  list shows refuses a second press, and a press from a page that is out of date is refused, one sentence and no write: a page drawn
  before an earlier press of that round, or drawn in an earlier stay of the ticket (it left and came back by another hand, so no
  press of this service came between: he would be pressing a round whose what-to-try his page does not show). Each press form carries
  `stay` (`view.stay_token`): the number of presses of that round that have stood and the stay the section shows (`began_at`). The press makes it again from its own record and kept list and compares the two as text;
  what the form sent is never parsed, so any other value (forged, mistyped, digits of another script, missing) is refused the same
  way. A ticket the kept list shows with no stay is refused as out of date.
- **A ticket comes back into a round only in a new stay.** A `done` press is superseded, and the ticket can be pressed again, only when
  the kept list shows the ticket in a later stay than the press's and the fresh row still carries the round's label. Nothing is
  inferred from `updatedAt` or from a comment. Otherwise the answer is "already pressed" and nothing is sent.
- **"Not known" and how it ends.** A write that got no answer is not known, never refused: a timeout, a connection lost, a
  2xx answer that is empty or not JSON, and a gateway answer (502, 503, 504 and the CDN origin errors 520 to 524, which say
  the board's application did not answer in time, not that it did not act). The board's own refusals (400, 401, 403, 404, 409,
  422, 500) are refusals, and reads treat every error as a failure. Every answer that is not usable carries what is known of it
  and nothing of what the board wrote: its status (also a 2xx with an empty, non-JSON, oversized or wrong-shaped body, which says
  "HTTP 200, answer empty" and the like), and `no answer after N s` for a timeout or `connection lost`.
  - **The press's time.** A press has 30 seconds (`PRESS_BUDGET_S`) for all its board calls. Its one write, the update, is given
    all that is left of them as its timeout (`HttpBoard.update_issue`), not the 5 seconds a read has (reads are bounded by 5 and by
    what is left). Notify the team and a new ticket keep the 5 seconds. After an update that got no answer the ticket is read once
    more, and its comments, the two reads sharing one budget of 5 seconds, so a press that waited the
    whole 30 can take about 35, and about 40 with the wait for the ticket's lock. A board was seen taking 13 seconds.
  - **Fits the server, and what the server costs.** waitress's `channel_timeout` (120 seconds, its default, not changed) closes only a
    connection with no request in progress (`maintenance` skips a channel that has requests, and a request stays queued on its channel
    until its task ends), so a request of 40 seconds is not cut. `view.js` posts a press with `fetch` and no timeout of its own. The
    Caddy block in `examples/Caddyfile.site` sets no timeout; Caddy's own defaults were not looked up or run here, so a deployment with
    a Caddy in front should be checked once for a response timeout shorter than 40 seconds. The server runs **8 threads** (`THREADS` in
    `qa/cli.py`, passed to waitress): a press that waits holds one for up to 40 seconds, and a second press of the same ticket waits for
    its lock 5 seconds and then says so. **At most 2 sign-in hashes run at once** (`signin.HASH_AT_ONCE`), however many threads there are;
    a sign-in that cannot get a hashing slot in 5 seconds (`HASH_WAIT_S`) is answered 503 with "Sign-in is busy just now. Wait a moment
    and try again. This was not counted as a wrong try.", the same words whether or not the username exists, taking no lockout tick
    (the slot is taken before the try is charged). Adding a user (the command) is not bounded by it. Against the container's
    `--memory 1g` (`examples/docker-run.sh`): a hash holds about 128 MiB, so two at once are about 256 MiB at most, and the other six
    threads hold ordinary requests, which are small; before this the limit allowed four hashes (about 512 MiB) and no more threads.
  - **Landed means its own comment is there.** After an update that got no answer (or a 500) the ticket is read again, and its newest 100
    comments (`settle.COMMENTS_READ`): the press's own comment among them means landed, the label on or gone. **The label gone without that
    comment has two causes the service cannot tell apart by the comment (W-H15):** another hand took the ticket out of the round and the
    press never landed, or the board applied the press's update and never wrote its comment. The board does one press as two writes for
    a caller with a board user's key, as the service is: the update first (status, assignee, labels), its comment after (read from the
    board's own PATCH handler, v2026.1202.0, by the item's owner), so a request that dies between them leaves the label changed and no
    comment. In both the notes did not reach the board. So a read made two minutes or more after the service stopped waiting (the
    give-back rule's own period, `GIVE_BACK_AFTER_S`) records only what it found, "the ticket no longer carried the label and the press's
    own comment was not on it" (`superseded`, `unsent_at`, and `given_back_at`, so a comment that turns up late still settles it, below),
    the notes that rode in it are his unsent drafts again, nothing is posted for them (he decides whether to send them), and wherever the
    ticket is next shown (its section in the waiting list, a pressed section, its Archive block, or "Notes on tickets that are no longer
    waiting") one sentence says "The comment of <press> did not reach <ticket>, which has left the round (by this press or by another
    hand: the board shows where it stands), so the notes that went with it are your unsent drafts again; nothing was posted for them."
    (to others, and once he no longer keeps them, without the part about the notes, for a day). When the read that settled it had the
    ticket itself in hand (the section's poll, an open of the view, the next press; not the board step, which has only its lists and
    makes no call for this) and the ticket stood as the press sets it (in progress, handed to the press's agent by the id kept from the
    board, carrying the label the press adds), the record ends "the ticket stood as the press sets it" and the sentence is "<press>
    itself landed on <ticket> (it was handed on and in progress when it was read, as the press sets it), but its comment did not reach
    the ticket, so the notes ...": how the ticket stood is said as of that read, never as the present, since another hand may move it
    while the sentence is shown. That is what was seen, and all that is claimed: a ticket another hand put in that state while the
    press's update was lost reads the same. A planning press names no agent of its own, so that is never said of it. Both endings, and
    the one below, are words of the record's answer; which of them a press ended with is its `outcome` code (W-J2, below), and that is
    what is read back. **That second press landed, so it stands as done (W-H16):**
    its row is `done` with the remark kept (`unsent_at`, its answer ending as above), so it has its pressed section and "where it is"
    line like any landed press, says that sentence there (to others without the part about the notes) for as long as the section stands,
    never offers Finish this press (no comment of it was seen), and is watched for its comment as the first is; the first stays
    `superseded` with nothing standing for the round, and one the board step recorded from its lists alone (its answer ending "the
    ticket itself was not in hand to see how it stood") becomes the second when a read the service makes anyway with the ticket in hand
    (Notify's read of a ticket no list holds, or lead_review's list in the accepted tickets read) finds it standing so, never the other
    way, never for a row kept by an earlier version, and never for one settled with the ticket in hand and not standing so; in both no
    "press again" is said, and a ticket that comes back into the round is in a new stay and can be pressed. Where the ticket waits
    again (that new stay, or its other round) neither press is said as how the ticket stands, which is no longer "has left the round"
    (W-H15 fix-1): nothing is said of it, except to the person who still keeps a note that went with it, in the past: "An earlier press
    of <ticket> (<press>) itself landed (it was handed on and in progress when it was read, as the press sets it), but its comment did
    not reach the ticket, so the notes ..." for the second, and "The comment of an earlier press of <ticket> (<press>) did not reach the
    ticket, which had left the round then, so the notes ..." for the first. Where it has not come back (its Archive block, "Notes on
    tickets that are no longer waiting", a pressed section) the sentence is as above.
    Before the
    two minutes it is held, as with the label on, for two reasons: a slow board may still apply an update the service stopped waiting
    for, and one that has applied it may still be between its two writes, the comment not yet written. A ticket with more than 100
    newer comments than the press's could hide it, and is then judged the same; its notes come back and nothing is lost. Landed settles
    the row as `done`, and **a draft it carried goes only when its words are in that comment** (`comments.carries_note`: the note as the
    service quotes it, line for line): one whose words are not there stays his draft, the row's answer ends "a note that went with it is
    not in its comment, and is kept as a draft", and he is told "<press> is on <ticket>, but a note that went with it is not in its
    comment: it is still here as your draft. Look at the ticket before sending it again." That is a returned draft he changed before the
    old comment landed late (the board has the old words), and a comment that is the press's by the rule below but carries none of the
    note (another board user can write one: the note is then never taken as sent). The comment with the label still on is treated as
    the board still applying the press: it is landed for the purpose of never pressing again. By the order above one press of the
    service's does not leave that state on the board (the label goes first); it arises when another hand puts the label back after
    the press landed, and it is what the stand-in board's `slow` can be set to. The sentence says the
    comment is on the ticket (the "where it is" line says the rest is not yet applied), and the section shows the press as pressed (no button) until the
    board has applied it and the next read of the board takes the ticket out of the waiting list. The time the comment was first seen is
    kept on the row (`comment_seen_at`).
  - **What is compared to recognise the press's own comment** (`comments.press_comment_found`), one rule and no times: a comment not
    deleted, by a board user (an author that is not an agent; a row that does not say who wrote it counts, as for the stakeholder's
    comments), whose first line is the press's fixed first line (QA complete, Accept, Accept, keep the flag, Write the ticket, Cut the
    ticket), whose LAST lines are exactly the "By" line and the commit line(s) that press wrote (kept on the row as `closing`; his notes
    are quoted with `> `, so they cannot forge them), and **whose id was not on the ticket when the press began**. The press's own fresh
    read is followed by one read of the ticket's comments, and their ids are kept on the row (`seen_ids`): one of those is never the
    press's, however alike, so an older comment of the same kind (a stay pressed, left and pressed again) never counts, and the board's
    clock and the service's are never compared. That read is one more board call for every press (three: the ticket, the comments, the
    update). If it fails, the row keeps no ids and its comment sign is off; a row made before these columns has none either. Such a row
    whose label is gone is settled `done` as before W-H15, but its notes are not said sent: they are kept as "may already have been sent"
    (Send again, Discard these notes), so they are never lost and never claimed to be on the board.
  - **Held.** No comment of the press, the label on or gone: the row is `unconfirmed`, stamped with when the service stopped waiting (`gave_up_at`, the clock read right
    after the update returned) and with what is known (the terse form, `the update: no answer after 30 s; the re-read: ...`, which is also
    what the log carries; the section says it for a person: "The board did not answer in 30 seconds. When the ticket was read again it
    still had the fdr_qa_1 label."). The notes that rode in the update are shown as "Sent with this press, kept here until it settles":
    they cannot be changed or deleted (a forged change or delete is refused in words and the text kept), and Notify cannot send them a
    second way. A note typed during the hold is a new draft with its own id: shown as not sent, kept by the settle, and Notify during the
    hold keeps it as a draft and says it will be there to send once the press settles. When the press settles done they go (they are on
    the board, those whose words are in its comment); when the button is given back, or its comment is found not to have reached the
    ticket, they are ordinary drafts again.
  - **The held wording.** One paragraph, which says once: do not press again; that it was sent once and the board may still be applying it
    (and that your notes went with it only to the person who pressed, and only if there were notes); what is known; "Reload this page to
    ask the board again. If the board shows no sign of it two minutes after the service stopped waiting for it, the press button comes
    back here"; and a link. The page without script says only that. The script, once it starts asking, adds its own line ("This page is
    asking the board again by itself."), and when it has asked for 5 minutes it says "This page has stopped asking the board; reload it to
    ask again." (With the view keeping itself current, W-H7, it says instead that it keeps looking for changes and will show how the
    press ended; see "Held presses" there.)
  - **How it is asked.** The section is marked `data-qa-pending="held"`, and `view.js` asks for it again (`GET /section?key=...&held=1`):
    the first ask 5 seconds after the page was drawn, then every 10, thirty asks (5 minutes) at most, stopping at once when the section is no
    longer held. A section is replaced unless the person is busy in it (`busy()` in `view.js`: text in its notes box, a press or note of that
    section in flight, or an opener (`<details>`) of its ticket open; where focus sits is not one of them; the view keeping itself current, W-H7, also counts a focused notes box). A section skipped because he
    is busy is tried again at the next ask. After a swap the focus goes to the new result sentence.
  - **The poll settles by reading one ticket.** That request reads the ticket (one call) and its newest 100 comments (one more; before W-H15
    only while the label was on). The board step, which has the label from its lists, reads the comments of each held press's ticket (one
    call each, the ticket left the list or not). A held press is read for at most once in 5 seconds (one ticket's floor, `fresh.TICKET_FLOOR_S`, kept on the row; the press's own read counts, W-J8) whoever asks, so 50 asks in a
    second make one read; the others get the kept state. A read that failed counts as the attempt: it is noted when it ended, so a board
    that does not answer is asked no more often than one that does. It queues no board refresh and never sends the update; the update is sent once in the
    life of a press, whatever opens the page or presses by hand. Opening the view settles held presses first, inside the request, so one reload tells
    the truth: every read it makes for them shares ONE budget of 2 seconds (`OPEN_SETTLE_BUDGET_S`), whoever opens the page, so a board
    that does not answer costs an open about 2 seconds however many presses are held; a held press that does not fit, or was read for in
    the last 5 seconds, is left to the poll, the board step or the next open. The board step does the same for each held press.
    A read that failed settles nothing and gives nothing back. When it settles done the person who pressed is told the ordinary result once, with
    the notes that went with it ("Sent, with your note."): by the poll of the page that was showing the hold, or, without script, by the
    next page he opens; while only the comment is there it says only that, and the "where it is" line says the rest. A held press's own answer
    says what is known of the board once (in the section), and a given-back press's sentence is said once.
  - **The button comes back** only when a read begun two minutes (`GIVE_BACK_AFTER_S`) or more after the service stopped waiting for the
    update finds no comment of it and the label still on (with the label gone, its comment did not reach the ticket, above). The count is from `gave_up_at`, never from when the request began. A row with no such time (a crash left it in
    flight, or it was made before the column) counts from its press's time plus 30 seconds; an in-flight row is taken for a crash's when older
    than 45 seconds. Giving back keeps the row as history (`superseded`, `given_back_at`), a new press can be recorded, and the drafts stay for
    it. It is logged (`press given back: kind=... ticket=... no sign after N s`). The section says why: "The earlier press (...) showed no
    sign on the board two minutes after the service stopped waiting for it, so it can be pressed again."
  - **A late landing after that.** A given-back press, or one whose comment had not reached the ticket, whose comment turns up afterwards, with the label on or gone, is settled as `done`
    (the drafts whose words are in it go) by: any Notify or press of that ticket, the board step, which reads each such press's ticket
    for an hour (`GIVEN_BACK_WATCH_S`) after it was given back, and the section's poll. **A returned note is never sent a second time
    from a page drawn before the comment landed.** Every way of sending from the ticket looks for the press's comment first, whichever
    notes are being sent and whichever round they were written in (Notify the team in a section and under the notes on tickets no
    longer waiting; Send to team in the Archive block, which is the button for a note typed there; a new press), with the one comments
    read the late watch makes (and one read of the ticket when the comment is there; only a round with a press given back inside its
    hour costs a read): a note of his on that ticket whose words that comment holds goes as sent and nothing is posted for it ("That
    press did land after all: your notes are on the ticket already. Nothing was sent."), a note typed again with the same words
    included; any other note is still his to send, is sent, and the answer adds "The comment of <press> reached <ticket> after all,
    with the notes that went with it as they were then."; when the comments cannot be read nothing is sent ("Nothing was sent: the
    earlier press of this ticket was given back, and its comments could not be read ..."). A press looks first in the same way and, if
    the comment is there, sends nothing and says so (when a draft stayed: "That press did land after all, but a note that went with it
    is not in its comment: it is still here as your draft."). The ticket being in a later stay since (a stay that began after that
    press's, or the fresh row blocked anew) is no landing, and a press then goes on, but a note the old comment holds still goes as
    sent first, so the new press does not carry it again. **"Did not reach" is taken back in words.** A press recorded as not having
    reached the ticket and then found on it (by a read, the late watch or a send) keeps `unsent_at` on its `done` row; one of an
    earlier stay of a ticket that has come back into the round is not made the round's press again, and its row is left as it was
    with `comment_seen_at` set (`presses.reached_after_all`), and a press that had landed without its comment is no longer that. To the
    person who pressed, wherever the ticket is shown (its section, the section of the ticket waiting again, its Archive block, a
    group under "Notes on tickets that are no longer waiting", or the top of that block when the ticket is shown nowhere else), the
    page says "The comment of <press> reached
    <ticket> after all, with the notes that went with it as they were then." for a day from when "did not reach" was recorded,
    whatever became of the notes since (kept, changed, deleted, or deleted and typed again in the Archive), in whichever form "did
    not reach" had been said (as the present state, or of "an earlier press"), and still after a newer press of the round; the
    "did not reach" sentence is gone from the same redraw. In a section that is not that press's (the ticket waits again, in a
    new stay or its other round, or a newer press stands for the round) it is said of an earlier press: "The comment of an earlier
    press of <ticket> (<press>) reached the ticket after all, with the notes that went with it as they were then." Where he still keeps a note that went with the press and is not in its comment, the page
    says instead "<press> is on <ticket>, but a note that went with it is not in its comment: it is still here as your draft. Look at
    the ticket before sending it again.", never both. In the Archive block a returned note can be sent (its button there says Send to team, W-J12) or deleted;
    it has no box to change it there, so it is changed by deleting it and typing a new one in the block's note box, which is a note of
    the Archive and is sent with Send to team. "Notes on tickets that are no longer waiting" is on the Planning tab and has no note
    box (delete, and Send to team); a closed planning ticket's block is at `?tab=planning&sub=archive`. Nothing is inferred from an agent's comment.
  - **Finish this press.** The press's own comment is on the ticket and, ten minutes after it was first seen (`FINISH_AFTER_S`; noted once, never moved, by whichever read first finds it with the label on: the press's own re-read, the poll, the board step, a late landing found by any of them or by Notify or a press), the
    round's label is still there (by the list as last read): the section says "The board recorded the comment of this press but did not
    finish the rest of it (the label change and the hand-over) N after writing it. Finish this press sends the same update again, without
    the comment", links the ticket, and offers one button. `POST /finish` passes the same gate, presser check and lock as a press and
    makes the same fresh read: with the label already gone it sends nothing. Otherwise it sends `PATCH issues/<id>` with `labelIds`,
    `assigneeAgentId` and `status` (the values `presses.decide` gives for the original press's kind and the ticket as it is now, never
    taken from the form) and **no `comment`**. It is recorded as a finish of the original row (`finishes`: when, by whom, what the board
    answered), not as a new press. A usable answer: "Finished: ..."; a refusal: "The board refused the finish: it said "..." (HTTP 422).
    The press stays as it was, and Finish this press is still offered."; no answer: re-read, label gone is finished, else it is held,
    never resent by itself: the answer says "The finish has not landed yet." and the section says "A finish of this press was sent N ago.
    <what is known, e.g. The board did not answer in 30 seconds.> It may still be applied, so Finish this press is offered here again two
    minutes after it was sent, if the label is still there then." Where it is, after a finish, is looked for from when the rest was
    applied, never from a read made before it. Whether it is
    offered and whether `POST /finish` may send it are one rule (`presses.finish_state`): never before the ten minutes, for a row with no
    comment seen, by a non-presser, or for a press of an earlier stay (by the list, by a later stay in the store, or by the fresh read's
    blocked time, the stay's rule), which is refused in words with nothing sent. Once a finish is answered, or a read finds the label gone
    (`rest_at` on the row), the section is the ordinary settled one at once, in the answer itself and on the next draw. While only the
    comment is on the ticket, the section's "where it is" line says "The comment of this press is on <ticket>, but the board has not yet
    applied the label change and the hand-over, so it has not been handed on.", and before the ten minutes "If that is still so ten
    minutes after the comment appeared, Finish this press will be offered here." A second finish changes nothing (nothing in it is added
    twice).
  - **The log.** A press that does not end `done` writes one line to the `qa` log: `press not done: kind=<kind> ticket=<identifier> the update:
    <status or no answer after N s>[; the re-read: ...] outcome=<held, to be settled by a read | refused, record taken back>`, and giving a
    press back, `press given back: ...`. Never a body, a key, a note or comment text, or the board's own words.
  - **A kept read is not the present.** A duration drawn from kept data is measured to when that data was read, never to now: where a pressed
    ticket is ("Being worked on by X for 4 minutes, as of 52 minutes ago"), how long a ticket has waited, and how long an accepted ticket has
    waited. Kept runs older than 2 minutes (`pressed.RUNS_STALE_S`) make no present-tense claim: "Was being worked on by X for 4 minutes,
    as of 52 minutes ago", "Last known: ...".
  A 500 to the update is treated the same way, not as a refusal: it can follow a write that was part done. A
  refusal with a status of 400, 404 or 422 may be about a label or agent the board no longer has: the kept ids and the time the
  labels were asked are dropped, so the next press and the next refresh look them up again, and the refusal says so. A re-read that
  fails: the record is `unconfirmed`, the section links the ticket. In both cases the drafts stay. A read begun before the press says
  nothing of it, and the list a read keeps is as of when the read began. Notify the team and New Ticket say it may have been sent and
  hold those drafts back: they stay, marked, and are sent again only by Send again, or deleted by Discard these notes.
- **Drafts are claimed.** The drafts a Notify or a press sends are marked as being sent by that request, in one transaction
  made inside the guarded block, so a second request at once finds none. They are deleted when the board accepts, released when
  it refuses or when something fails on the service's side before the board answered, and held when it did not answer or
  something failed after it did. **A draft being sent is neither deleted nor changed** (W-J11, `store.delete_drafts` and
  `store.drop_draft` / `store.change_draft` honour the claim): Delete this draft or Save the change from another tab while Notify
  the team sends it says "That note is being sent to the team just now, so it was not deleted." (or "as it was, so your change was
  not made"), and the three ends: "Look again in a moment: sent, it is gone from here; refused by the board, it is a draft again; and
  with no answer from the board, it is kept as may have been sent."; what was claimed is what goes. A claim never outlives its
  request: every end releases, deletes or holds it, a failure on the service's side too, and a start turns one an earlier process
  left into held, which Discard deletes. Then as before: sent, it is gone; may have been sent, it is
  kept held; refused, it is back as a draft and can be deleted or changed. A note riding a press in flight says, as before, that it
  went with a press the board has not answered yet. When the service starts, every claim an earlier process left is turned into held: it may have
  been sent, so it is neither released nor hidden, and its owner sees the two choices. **A claim whose end could not be written**
  (W-J20: the board took the comment, or did not answer, and the store write that records it failed) is held by the same rule at the
  next draw, with no restart: a claim older than the longest a request holds one (`presses.STALE_INFLIGHT_S`, 45 s: the press's 30 s of
  board time, the re-read's 5, and a margin) is held (`store.hold_stale_claims`, the claim's time kept in `draft_claims`), and its
  drafts are drawn as may have been sent, with Send again and Discard these notes. An end written later still counts: sent, they go;
  refused or riding a press, they are drafts again. Text typed that equals a draft already
  saved in that section is not saved again, so it is not sent twice. **The same words are one draft** (W-H7 fix 3): Save note with
  the words of a draft he already keeps for that ticket and round (unsent, not held back, not being sent) keeps nothing new and says
  "That note is already saved as a draft, so nothing new was saved."; and the store itself (`Store.save_draft`, in one transaction)
  never keeps a second identical draft, whatever posts it (a second Save, a plain post without script, a repeated or forged one).
- **What Notify posted is shown at once** under the notes already sent, from what the service kept, and stays until the
  ticket's comments, as read, hold that text. It is never dropped by the time of a read alone.
- **The deployed commit** and the closing lines are as above. The board's own words in a refusal have the key and any bearer
  token taken out.
- **Planning tickets** are the open tickets of the Planning project that carry `fdr_question` and are assigned to
  `FW_Strategist`, longest-waiting first. Each shows its stage (`Planning`, or `Written, ready to cut` once a comment of the
  stakeholder starts `Write the ticket`), the Strategist's last comment and nothing else of the ticket, his drafts, and one
  button. A comment is the stakeholder's when its first line is the fixed one and its author is a user (`authorType`
  `user`); where a row carries no author field the first line alone decides. The Strategist's last comment is the newest
  non-deleted one whose `authorAgentId` is the id of the agent named `FW_Strategist`; where no row carries an
  `authorAgentId`, the newest by any agent (`authorType` `agent`); where no row says who wrote it, the newest that does not
  start with one of the service's own lines. "Newest" is by `createdAt`; a comment with no readable time is the oldest, and
  among equals the first listed (the board lists newest first) wins.
- **A pressed ticket keeps its section** from the press until its next check is ready. A ticket this service pressed (QA
  complete, Accept, or a planning press recorded `done` or `unconfirmed`) stays in the view, in its place by when it began
  waiting, whether or not the board's labelled lists still hold it. The section is drawn from the press record, which keeps
  the ticket's identifier, title, board project's name and summary as they were when it was pressed (columns of `presses`;
  a file made before them gets the columns when opened, and a press with no kept head is not drawn). It shows the head, the
  result of the press and where the ticket is, with no note box and no press button. It ends when the ticket carries a
  waiting label again (it is then an ordinary section for the new round), when the board shows it `done` or `cancelled`, or
  `pressed.PRESSED_KEPT_S` (one day) after the press; an ended section is no longer drawn, and the list shows only what
  carries a label. A ticket still in the list the page was drawn from, with the press's round and stay, is shown pressed.
- **Where a pressed ticket is** is one read of the board's runs: `GET <base>/api/companies/<id>/heartbeat-runs?limit=200`
  (`pressed.RUNS_LIMIT`), scoped to the registration's company, added to `Board` as `runs(limit)`. The board answers the newest
  runs first, a row is about 4.4 kB, so the read is the newest 200 runs of the whole company, well under the 4 MB a read takes.
  "N ahead" is counted within them. The read asks for 200; that fewer than 200 coming back means the board's whole history is an assumption not yet confirmed on a real board. A ticket whose latest run is older than the window has no run in it: the read keeps how many
  runs came back and the time of the oldest, and a read that does not reach back to the press leaves where the ticket is "not
  known" (below), never "nobody". The fields used, confirmed on a board, are the top-level `issueId`, `agentId`,
  `status` (`queued`, `running`, and any other as ended), `createdAt`, `startedAt` and `finishedAt` (null while running). A row
  is read defensively: a field that is not a string, or a time that does not read, makes that row count for nothing; it never
  fails a page. One deciding
  function (`pressed.where_is`: the runs, the ticket's id, the press time, the agents, `now` and how far back the read reached) answers one of four, in words:
  - **Queued:** "Waiting for <agent>, N runs ahead" (or "next in line"). N is that agent's runs that are running or were queued
    earlier, whatever ticket they are for.
  - **Running:** "Being worked on by <agent> for N minutes."
  - **Nobody on it:** the ticket has no queued or running run and `pressed.NOBODY_AFTER_S` (5 minutes) have passed since the
    press, or since its last run ended if that was later: "Nobody is working on this ticket, and no run is waiting for it. That
    means something has gone wrong", with the link. Before that: "Handed on, and waiting to be picked up." This is said only when
    the read reaches back to the press: fewer than `pressed.RUNS_LIMIT` runs came back (the read is the whole history), or the oldest
    run read is at or before the press.
  - **Not known:** no run read is for the ticket, `pressed.NOBODY_AFTER_S` have passed, and the 200 runs read are all newer than the
    press, so the board's older runs, which may hold the ticket's own, were not read: "The board's recent runs do not reach back to
    when this was pressed, so where it is cannot be told", with the link to the ticket. A read kept by an earlier version of the
    service, which did not keep how far back it reached, reads the same way until the next refresh.

  Agent names come from the kept agents (id to name); an id not kept is "an agent". The read is a step of the refresh
  (`runs`, after the board), made only while a pressed ticket has a section, and kept in the store (`board_runs`) as of when
  the read began. A page is drawn at once from what is kept and says how old that is ("as of 5 minutes ago"), or, before a
  read made after the press has arrived, that it is being read; a read that failed is one sentence in the section and the rest of
  the page is unaffected. A first open never makes the read in the request: it queues it behind the page. With script,
  `view.js` asks again 4 seconds after load, then 12 seconds after that answer and 30 after the next, restarting from the first delay at each press, while a section is
  marked `data-qa-pending`. It asks for that section alone, `GET /section?key=<key>` (keeping `?frame=1`), which answers one
  section's HTML from what is kept and starts no board refresh; the runs step is queued behind it, under the lists' floor (W-J8, above). It swaps in the section,
  never one he has the focus in or whose boxes hold text that differs from what they started with; without script the next
  load shows it. A section marked `data-qa-pending="held"` is a press the board did not answer (see "Not known and how it ends"):
  it is asked for as `&held=1`, on its own longer schedule, and settles by reading that one ticket; no runs read is queued for it.
- **Calls for this:** none when no pressed ticket has a section. With one: one read of the runs, and one read of each pressed
  ticket that has left the lists (to see that it was closed). A ticket found closed is remembered with the runs and not read
  again.
- **Nothing he typed is dropped.** What is typed in a note box is saved as a draft before anything else is decided, so no
  refusal loses it: the ticket is in no list, it was already pressed, the page is stale, the lock could not be had, a label or
  an agent is missing. A post for a ticket no list holds saves it under the ticket's id (the form names its identifier, kept
  only when it is one of this board's).
- **The service writes only to tickets it has itself read.** It never writes to a ticket it has not read from this project's
  board and found to be this project's: for a Notify on a ticket no list holds, the ticket is read fresh first (the first board
  call), and the note is sent only if the read succeeds and the row's identifier carries the registration's ticket prefix and,
  when the row names a company, it is the registration's; else nothing is sent and the drafts stay. The identifier shown and kept
  is the board's, never the form's (the note form carries one for display only). A draft saved for a ticket no list held is not
  confirmed: it is listed under the identifier this service's own press record of the ticket kept, with its link, and with none as
  "A ticket this page could not confirm", never with the board's internal id; with delete and Notify; it never calls the board when saved,
  and a user holds at most 50 such drafts (`MAX_UNVERIFIED_DRAFTS`), the 51st refused in a sentence with the text left in the
  box. Drafts that may already have been sent can be deleted from another round or from the block and nothing else: a post that
  asks to send them again is refused.
- **His drafts follow the ticket.** His unsent drafts for a ticket are shown wherever the ticket is: in its section when it is
  waiting in another round, pressed, or a planning ticket, under a sentence naming the round they were written in, each with
  delete, and one Notify the team (one `QA notes` comment on that ticket) for the drafts of a round. When the ticket is
  shown nowhere (closed, cancelled, gone), they are listed under "Notes on tickets that are no longer waiting", beside the New
  Ticket box, with the ticket's identifier and link, delete and Notify the team. A draft is never left with no place.
- **The notes already sent** are the ticket's `QA notes` comments among its newest 20, oldest first, in round two only
  those after its newest `QA complete`, shown as he wrote them (the quote marks the service added are taken off) and escaped.
- **In place.** Every action is an ordinary form post. Without script the answer is a redirect back to the view at
  that section's anchor (`#acts-<key>`, keeping `?frame=1`) and the section shows the result sentence in the place of the
  button on that load only (kept by the session for ten minutes at most). With script, `view.js` posts the form with
  `fetch`, sending the header `X-Qa-Block: 1`; the service answers that one section's HTML from the same template
  (`_acts.html`) and the script replaces that section only. A ticket that left the list is said at the top of the page.
  While a form's request is out, the buttons of every form of its section are off (the answer draws the whole section, so a second
  post from it meanwhile, such as Delete this draft while Notify the team is sending that draft, would be answered about a state the
  first is changing: seen saying "Nothing had gone to the team" of a note that was posted), and a second submit is ignored. With them go the
  buttons that belong to one of those forms from outside it (`form=`): the ticket's card on the six-lane board, whichever of the two
  the press came from. A primary
  button that is off is grey with white text and no pointer. **A press on its way says so** (W-J9): from
  the press until the service answers, a line after the row of buttons says "“QA complete” is on its way to this service. This section
  will show what it did when the service answers." (the pressed button's own name: Start, QA complete, Accept, Save note, Notify the
  team, Send to team, Finish this press, a draft's Save the change or Delete, ...). A screen reader is told it once, politely: by the
  foot bar's live line while the page asks (the bar is cleared when the answer comes, so it never still says it), else (the page has stopped
  asking: signed out) by the line itself. The function (`showSending(form, button, deps)`) takes the form and the button, not the section, for the lanes' cards. When
  the script cannot get a section back (a refusal, a lost connection, the front's 502, 503 or 504, an error, an answer that is not a
  section), nothing is posted again and nothing typed is lost: the button is back, with the focus, and the section says it is not known
  whether it was sent (it may have gone through, or not), that the text is still in the box and to copy it before reloading or signing
  in again, then to look at where things stand before pressing again; after a 403 it says nothing was sent and links the sign-in page
  in a new tab. A press that fails again says it once: the sentence of the earlier failure goes. **Run it again** is a plain form post the browser follows (the page goes to its answer), with script too: it says it is
  on its way the same way until the next page comes, a second press meanwhile is not sent, and coming back to the page from the
  browser's history it is as before the press (a button the browser restored turned off is turned on). If that post fails, the
  browser's (or the front's) own error page is what shows; if no page comes at all (he stopped the load), the button is back 30
  seconds after the press (`RERUN_BACK_MS`), and a second post then is answered "Already asked". After a
  swap focus goes to the result sentence. `view.js` focuses only the sign-in form's first field. The submit handler takes its form, button, `fetch` and document as
  arguments and is tested under `node --test` against small stand-ins for them.
- **Nothing a person typed is logged.** A request is logged by host, method, path and status only.
- **Calls:** a press is two board calls (the fresh read and the update), plus one read of the labels or agents when a
  name is missing; Notify the team is one; New Ticket is one, plus one lookup when a name is not kept. A refresh queued before a board key or address changed, or begun with the earlier one, writes nothing when it ends (the
  project object it took up is no longer the registry's) and queues a fresh read; the check and the write are made under the
  project's lock in the registry, which a swap is made under, so no swap comes between them. Planning tickets add
  to the refresh one more ticket list (side by side with the two waiting ones) and one comment read for each planning ticket
  (in the same wave when the kept list knows the Planning project and the Strategist, else right after it). A board with
  no `fdr_question` label has none of these.

### What is running where

- **Environments** are named `dev` and `production` in the status shape. The registration's
  `prod_status_url` is the address of `production`.
- **An app with a status address is asked and its answer is all that counts.** What was posted
  for it is kept and never shown as current, not even while the app does not answer. An app with
  no address shows what its build posted, with when.
- **An app that does not answer** shows as not answering, with when it last did and what it said
  then (the last good status, labelled), and what the latest ask came to.
- **The refresh** (one at a time per project; a page is drawn from what is kept and reads behind
  it) has six steps, in this order: the board, the board's runs (only while a pressed ticket has a section), every status address
  side by side, the accepted tickets, the git host's commit counts, the pull requests. The view's read is the first three and the last
  (never the pull requests on a first open). The status page's read is the first five, and
  its last two of those are never read in the request: a first open reads the board and the status addresses and queues the rest.
  Steps asked for while a read holds the lock are queued and run when it ends. A board that just
  failed is not read again within 10 seconds of an open. An ask that raises is that app's problem
  and leaves every other app's kept status as it was.
- **Dev ahead of live** is one git host read per app, `GitHost.commits_ahead(repo, live, dev)`, for
  GitLab `GET <git_api_url>/projects/<quoted git_project>/repository/compare?from=<live>&to=<dev>`
  with the repo's read-only token (`repo_tokens[<repo name>]`) in `PRIVATE-TOKEN`, counting `commits`.
  It is read only when both commits are the apps' present word and differ, kept 10 minutes for
  that pair of commits (a new commit is counted at once) and shown with its age. A failed read is
  not repeated within a minute. A count of 0 for two different commits can mean dev is behind live, and the page says so.
  GitLab sets `compare_timeout` when the diff part of the compare gave up; the count is then
  shown as "at least". A compare larger than the body cap is said, not parsed.
- **Accepted tickets waiting for a release,** per app, grouped by its `board_project`. The rule,
  confirmed against a real board, is one function (`accepted.waiting_for_release`): a ticket is
  accepted and waiting when it is in the app's board project, carries the label `lead_review` or
  has status `done`, and was last changed after the live build's `deployed_at`. With no live
  status, every such ticket counts. It goes by the board's dates, and the page says so. A ticket
  whose change time cannot be read is said, not counted either way. Each row is checked on its own
  word (`status` is `done`, or its labels include `lead_review`), whatever query it came in. The read
  is two calls, the tickets with `lead_review` (`?labelId=`) and the tickets with `?status=done`,
  both company-wide, with no `limit` and no project filter, plus the project names when one is not
  yet known. It runs in the status page's read only. What is kept is only what the page lists
  (identifier, title, board project, change time) of tickets in a registered `board_project`. When
  the answer is larger than the 4 MB a read takes, or the board refuses, the page says the accepted
  tickets could not be read and why; it never says that none are waiting.
- **The latest harness result for the dev commit** is a parameter of `statuspage.build` (`harness`: app to the words and the link); the status handler fills it from the kept runs by the same function the view
  uses (`harness.tested`). A commit with no run says what the view says: no result, which is not a pass.

### Harness runs

- **Every run is kept** in the project's SQLite file with its suites and cases: two posts for one commit are two
  runs, and none replaces another. The newest 200 runs of each app are kept (`MAX_RUNS_PER_APP` in `store.py`,
  by arrival), and always the newest run for the commit the app has deployed, so a flood of runs for other commits
  cannot remove the one the view shows; an older one goes with its suites and cases. A run is at most about
  850 KB, so the worst case is about 170 MB of runs for an app. Removing an app on the settings page drops its runs.
- **What is shown as current** is the latest run for the commit an app's present dev status reports: the latest
  to arrive, whatever `started` the build reported (`started` is shown as reported, and a clock that is wrong
  cannot hide a later run). The harness page lists runs newest first by arrival too. A run for another commit is kept and listed on the harness page,
  and is nowhere shown as current. The view's "What was tested" (per app: totals, how long ago, the link, each
  suite and case by title with a skip's or failure's reason) and the status page's line read the same
  `harness.tested`. With no run for the commit the old sentence stands; with the commit not known, the view says no
  result can be matched. Neither is ever drawn as a pass.
- **`/harness/`** is signed in for any user of the project, in the window's navigation, and keeps the frame
  marker. It lists runs newest first (when, app, commit short with the full id in a `title`, totals, whether it
  is the run the view shows, the link) and filters by `commit` (a full id or its start), `suite` and `case`
  (parts of a title, without regard to the case of ASCII letters only: `É` and `é` are different) as plain GET parameters of a form that needs
  no script. Filters combine; a suite and a case together are one case in one suite. `?run=<id>` opens a run to
  its suites and cases. At most 100 runs are listed, with a sentence when more match. Everything a build posted is escaped.
- **Run it again** is a form on the view and on the harness page. It is drawn only when the registration has a
  `harness_webhook` and only to a signed-in `presser`; with no webhook secret named `harness`, or one shorter than 16 characters (`SECRET_MIN`), it is drawn
  disabled with a sentence, and nothing is ever called unsigned. It posts to `/harness/again` behind the same
  origin and form-token check as every form (it is not in `API_ROUTES`), then the presser check (403 and no call
  for anyone else). It makes one POST to `harness_webhook` with a 5 second timeout, never following a redirect,
  and answers in one sentence in the place of the button. The result is not waited for: the project's own job
  runs the tests and posts them to `/api/harness`. A second press for the same app within 30 seconds calls
  nothing and says how long ago it was asked; a call that failed gives the claim back.
- **The destination rule.** On the settings page the harness webhook's address and its secret go together:
  changing the address to another origin while a harness secret is kept needs the secret typed again in the same
  form (the field `webhook_secret`), and what is typed is the one kept. Without it nothing is sent and nothing
  changes.

### The settings page

`https://qa.<domain>/settings`, for a signed-in user who is in the project's `pressers`. Signed out goes to
the sign-in; any other user gets 403 and one sentence. Each
change is a form post to its own address under `/settings/` (`secret`, `token`, `webhook-secret/remove`, `app`,
`app/edit`, `app/remove`, `board`, `git-api`, `harness-webhook`, `links`, `releases`, `look`, `user`,
`user/remove`, `password`, `presser`, `presser/remove`, `switch`, `chat-ceiling`) and passes the same gate as every post: the form
token tied to the session, the origin check, and a signed-in user. None is in the bearer-token set. The page
works with no script. An answer to a post is the page itself, never a redirect (a reload asks again), except
that a change to your own password or your own user ends your session and answers a redirect to the sign-in.

- **Where the values live: the two files.** The files stay the store. A change rewrites the one file it touches
  whole (a temporary file made exclusively next to it, fsynced, then `os.replace`), after the loader's own
  functions (`parse_registration`, `parse_secrets`) have checked the whole new content, so a file the service
  wrote is one it can load. The secrets file stays mode 600; the registration file keeps its mode. A change
  that touches both files (an app and its token) writes both temporary files first and replaces them one
  after the other; a crash between the two replaces leaves files the loader refuses, and an administrator
  puts them right by hand. The service's user needs write access to `QA_PROJECTS_DIR` and `QA_SECRETS_DIR`.
- **How a change reaches the running service.** Under the project's one lock (`Registry.lock`) a change reads
  the files as they are then, decides, writes, and swaps the project's registration and secrets in the
  registry, in both host entries, keeping the same store. The next request uses the new values with no
  restart; a request in flight keeps the objects it started with. The bearer gate reads the project's token
  for each request, so a new project token works at once and the old one is refused at once. `Registry.users`
  takes the same lock, so a sign-in never reads a half-changed pair of files. A change that must try a value
  first decides and tries before taking the lock, so no lock is held while a host is asked, then decides again
  under the lock from the files as they are; two changes at once lose neither.
- **One process per data directory is assumed.** The lock is in the process. A second service process on the
  same directories, and the `qa-service user` command, do not take it: the command can lose a change made at the
  same moment by the page, and a second process holds the registration it loaded until it restarts, though it
  reads users from the file on every request.
- **Secrets are write-only.** No response, template context, log line or record holds a stored secret or a
  password. The page is built from plain data (`settings_page.build`) that holds, for a secret, a flag and
  two words: when it last changed on this page and who changed it. A secret never changed on this page shows
  "Set. Not changed on this page yet." Its inputs are empty `type=password` fields. The one exception is the
  project's own token, shown in the response to the press that made it and nowhere after.
- **The kinds of secret are one table** (`settings_rules.KINDS`: kind, label, one per project, per repo or per
  webhook name, how a new value is tried, and the name the record knows it by). A kind added later is a row.

  | Kind | One per | How a new value is tried before it is kept |
  |---|---|---|
  | Board key | project | `Board.who_am_i` with the new key must report the registered company and no other, and not an instance admin (the view's rule and sentences, `refresh.key_refusal`) |
  | Git token (read only) | app | `GitHost.reads_repo`: one `GET <git_api_url>/projects/<quoted git_project>` with `PRIVATE-TOKEN`; a 200 naming that project (by path, or by number) is a read |
  | App token | project | Not tried: nothing certain to try it against. Kept when printable ASCII with no space, up to 512 characters |
  | Project token | project | Made by the service (`secrets.token_urlsafe`), never typed |
  | Webhook secret | name | Not tried. Kept on the same rule as the app token |
  | QA chatbot API key (Anthropic) | project | `Model.try_key`: one token count of one word at Anthropic's API, which is free; a refusal (401, 403) or no answer is the sentence. It goes to Anthropic's API (`model.API_ADDRESS`, fixed in code) and to nothing else |

  A status address is asked once with the current app token (`AppSite.status`) and kept only if it answers in
  the status shape for that app and that environment; an address that is not changed is not asked, and an empty
  one is allowed. There is no "save without checking". A value that is refused says why in one sentence that
  quotes no secret, ends with "Nothing was changed.", and leaves the old value, the file and the memory as they were.
  A refused try of a board key or a git token says one of two things, as a status address does: the host did not answer
  (unreachable, timed out, a gateway or server error, an answer that is not JSON), or it answered and refused (the key does
  not reach this project's company, reaches more than one, is an instance admin's, or the token cannot read that repo). No
  status code, exception name or timing is in it.
- **A stored secret is never sent to a destination its holder did not type it for.** A presser can replace any
  secret and can never read one or make the service send a stored one somewhere new.
  - The board key goes with `board.base_url`: a base address on another origin (scheme, host or port) is kept only
    when the board key is typed in the same form; that key is tried at the new address and both are kept, or neither.
    A change of path on the same origin needs no key.
  - The git tokens go with `git_api_url`: an address on another origin is kept only when a token is typed for every
    app in the same form, each tried with `reads_repo` at the new address. A changed `git_project` keeps the same
    host, so the stored token is tried again; that is allowed.
  - The app token goes with the status addresses: an address whose origin no stored status address of the project
    (any app, either environment) has is kept only when the app token is typed in the same form. The try uses the
    typed token and never the stored one, and the typed one replaces the stored one only if the try succeeds. An
    address on an origin already in use is tried with the stored token.
  - Without the secret the answer says it must be typed again because its destination changes, and nothing is sent
    and nothing is changed. The page says the same beside each field.
- **Addresses that are not public names are refused,** by the loader and so by the page: a `board.base_url`,
  `git_api_url`, status address or `harness_webhook` whose host is an IP address (v4 or v6), `localhost`, a name
  with no dot, a name ending in a number, and any host that is not plain letters, digits, dots and hyphens (a `%` escape, a bracket, a backslash, an underscore) or any address with port 0. The rule reads the address as written: a public-looking name that resolves to an internal address is not caught, because the service makes no lookup when it validates. A status address that is refused says only that it did not answer, or
  that it answered but not in the status shape: no status code, no timing.
- **`look` and `releases` are bounded:** plain JSON no deeper than 8 levels and under 16,000 characters, with no `NaN`
  or `Infinity`. The loader checks it too, so a file that holds more is refused at start with a sentence.
- **Two decisions, one hold of the lock.** A change decides and tries before the lock and decides again under it. If
  the second decision needs other tries than were made, the lock is let go and the whole change starts again, once;
  a second difference is refused with a sentence.
- **What follows a replaced file** is tried step by step: the record, ending a user's sessions and dropping a removed
  app's kept status and commit count. A store that cannot be written is found before any file is replaced and
  nothing is changed. If a step fails after the files were replaced, the page says the change was made and names the
  step that did not finish. A pair of files of which only the first was replaced is said so, with what to check.
  Temporary files `<name>.json.<id>.new` older than five minutes are removed at start and before a write.
- **Passwords are typed twice;** a refused form is drawn again with what was typed, except secrets and passwords.
- **What is edited in place:** the apps (add with its git token in the same form, edit, remove with its token; the
  name is fixed once made), the two status addresses of each app, `git_api_url`, the bubble's `links` (one row for each link, each with a remove tick, and one empty row to add), `releases` (a JSON list in one
  field, still checked only as a list of objects), `look` (a JSON object in one field), `harness_webhook`, the
  board's `base_url`, `ticket_prefix` and `planning_project`, the `pressers`, and the users. Each is checked by the
  loader's functions and refused with the loader's sentence, naming the field. **Shown and not edited:**
  `qa_host` (a host name is also a front-door entry), the project's name, `board.company` and
  `dev_origins` (also the framing policy). A new app name is lower-case letters, digits and `-`.
- **Users.** Add one (username and a password of at least 12 characters, optionally a presser), remove one, set a
  password. Passwords are hashed with `signin.hash_password` and never echoed. Removing a user or setting a password
  deletes that user's session rows at once (the fingerprint rule would end them at the next request anyway). A
  presser who is not a user is allowed and the page says they cannot sign in. **The last presser cannot remove
  themself,** by leaving `pressers` or by deleting their own user, and no change may leave the project with no presser
  who is also a user. A refusal is one sentence.
- **A locked-out project.** If the only presser can no longer sign in, the server administrator runs
  `qa-service user <project> <username>` (adds the user or sets a password); the running service reads that on the
  next request. If the username is not in `pressers`, the administrator adds it to `pressers` in
  `<QA_PROJECTS_DIR>/<project>.json` and restarts the service: the registration is read only when the service
  starts, so a hand edit of that file (this one, or any other fact) is not seen until the restart.
- **The record.** Each change is a row in the project's SQLite file (`settings_changes`): when, who, and the
  name of what changed ("board key", "git token of website", "presser added: dana", "app website: dev status
  address"), never a value. A secret's "last changed" is the latest row that set it. The page shows the latest 50, newest first.
- **Never framable.** `/settings` and everything under it (GET or POST, any query, errors) are answered with
  `frame-ancestors 'none'`, with or without the frame marker. Asked for with `/settings?frame=1`, the page is still a link to the
  settings page with `target="_top"` and carries no form and no secret state, but it is not framable either. The navigation shows
  "Settings" to pressers only; in the framed view it opens in the whole tab (`target="_top"`, no frame marker).
- **Tested** with the fakes and no connection: access, the origin and token on every post, every kind of secret tried
  and refused, the files written loadable and private, a change seen on the next request, two threads changing at
  once, users and their sessions, the last-presser rule, the record, and a search of every response, template
  context, log line and stored row for every stored and submitted secret.

### Feature switches

The service has no dev instance, so work that is merged and not yet accepted ships behind a **soft switch**
(FWADR-049 decision 4a): per project, off until a presser switches it on from the settings page, and changed on
the running service with no deploy and no restart. If switching one on breaks something, switch it off again.

- **One list.** `qa/switches.py` `SWITCHES` declares every switch: `Switch(name, sentence, item, added)`, the name
  the code asks for (lower-case letters, digits and `-`), the sentence a presser reads on the settings page, the
  W-item that added it and the date (`YYYY-MM-DD`). The list is checked when the module loads; a malformed entry or
  a name declared twice stops the service. It is empty while no feature waits for acceptance.
- **One call.** `switches.is_on(project, name)` answers whether the switch is on for that project now. It reads the
  project's store (`feature_switches`) on every call: nothing is kept across requests, so a switch changed by one
  request is seen by the next, on any thread. A name not on the list raises `UndeclaredSwitch` and logs the name; it
  is never "off". Inside a request that is the ordinary error page ("Something went wrong").
- **Per project.** The state lives in the project's own SQLite file. One project's switch never touches another's.
- **On the settings page** the switches are the first section, above every other; only the answer to the last change
  and a project token just made come before it. Each declared switch is listed with its sentence, who added it and
  when, its state, and a button to switch it. The post (`/settings/switch`, `name` and `state` = `on` or `off`) passes the same gate as every
  settings change and the presser check; a name not on the list or another state is refused with one sentence and
  changes nothing. Each change is a row of the record: who, when, and `feature switch <name>: on` (or `off`). With
  no switch declared, the section says so in one line: **the list is empty since W-J16** (the switches are paused until the new
  structure is fully live, the spec's settings page; `lanes` was the last, removed with its feature on for good), and stays as the
  place a later switch would go. The try harness's `switch` control refuses every name in a sentence.
- **A stored name no longer on the list** is never shown and never on; it is deleted when the store is opened, and
  one log line names what was removed.

**Adding a switch.** Add one entry to `SWITCHES`, for example
`Switch("new-thing", "Draws the new thing on the view.", "W-X1", "2026-12-05")` (a made-up one), in the item that builds the
feature. No migration and no setting: it ships off.

**Building behind one.** Every branch of the feature asks `switches.is_on(request.project, "new-thing")` (or the
`Project` a background task holds), and off, the service behaves exactly as it did before the feature. Test both
states with the helper in `tests/switch_help.py`: `declared(name)` puts a switch on the list for one `with` block
(the shipped list is never edited by a test), and `each_state(test, project, name, check)` runs `check(False)` with
the switch off and `check(True)` with it on, each as a subTest.

**Removing a switch.** Once the stakeholder accepts the feature, the switch is removed in a change of its own: its
entry leaves `SWITCHES`, its off branches and its off-state tests go, and the feature is simply on. The row left in
each project's store is deleted at the next start.

### The open view keeps itself current

Always on (W-H7; the feature switch it shipped behind was removed by W-J13, with the page that was drawn once and never asked). A
page drawn by the old code with that switch off and left open through the install polls nothing: it is simply an old page, and a
reload is the new one. The numbers are in one place, `qa/fresh.py`, and reach the page from the service.

- **The page asks.** While the view is in front (Page Visibility), `view.js` asks `GET /view/version` every 20 seconds
  (`fresh.POLL_EVERY_S`). The answer is small JSON from the store: the version, the ages period, when the board was last heard from in
  words ("Heard from the board 2 minutes ago.", or "The board has not answered: it was last heard from 9 minutes ago."), whether its
  latest read went well, and `signed_in`. No board or git call is made in the request.
- **The version** is a digest of what the board part of the view (its head, the tab row and counts, every ticket's section) would draw
  for this person now, built from the store as the page is, with every age taken out (`fresh.version`). It moves when a ticket
  arrives, leaves or changes stage, a count changes, a press is recorded, held, settled, given back or finished, a note is sent, a
  draft of his changes, the pull requests or "where it is" change, or the clock itself makes a change (Finish this press offered, a
  pressed ticket's section ending). A read that found nothing new does not move it, nor does a poll. Ages ("Waiting 3 hours", "as of 5
  minutes ago") are drawn again on their own period: the answer's `ages` moves every 5 minutes (`fresh.AGES_EVERY_S`), and the page then
  draws again, silently, only the sections nobody is in. A label recheck (once an hour) moves the version once; nothing is drawn for it.
- **The poll remembers its version** (W-J20, `qa/version_memo.py`). The poll used to build the whole view to digest it (13 ms a poll at
  30 open tickets, 46 to 53 ms at 500: a viewer scripting 50 polls a second took a core). Now its answer (the version, whether the
  waiting list and the boards are drawn) is remembered per project, under a key of everything the poll's build reads that the store
  does not hold (the person, so his role and his drafts; framed or not; the sub-tab; the tab an open Archive names; the phase as the
  address gives it; the deployed framework commit), and is used again only while (1) the store's revision is the one it was built at:
  SQLite's `data_version` on a connection the store keeps open for it (`store.revision`), which moves whenever any other connection
  commits a write to the file, whatever it wrote and whoever wrote it (an earlier version after a rollback too), with a nonce made
  with each Store and with each file found at the store's path (a file put in its place under the running service is opened anew);
  no table or trigger is added (a first try with a trigger per drawn table cost every connection of every request about 0.2 ms of
  schema reading). With that connection open, the last of a request's connections to close is no longer the file's last, and SQLite
  would no longer checkpoint the write-ahead log at each close: finished writes would sit in the `-wal` file alone (measured: a copy
  of the `.sqlite3` file alone then missed writes, or could not be read). So each of the store's connections does it at its own close
  when the log is not empty (`store._Connection`): the log is copied into the file and emptied, without waiting for another
  connection, whose close then does it. The `.sqlite3` file holds every finished write when no request is in flight, as before; what
  differs is that an empty `-wal` and a `-shm` stay beside it (they were removed at each close) and that a read's close costs a stat
  and not a checkpoint (a poll's build at 30 open tickets 29 ms before, 11 ms after). "Backup" is as it was; (2) the registration is the one it was built under (a settings change makes a new one); (3) the clock has crossed
  none of the times at which the clock alone can change the version (`view.clock_turns`: a press's day from when it was pressed and
  from when its comment was said not to have reached the ticket, Finish this press's ten minutes from its comment seen, a finish's two,
  the runs read growing stale after two minutes), each widened by a millisecond. Every other use of the clock in a build is words the
  version leaves out, the apps' day (not in it) or a kept read's own time. It is kept only when the store's revision was the same before
  and after the build and the clock is not at a turn; at most 32 a project, the least lately asked going first. So the answer is the
  build's, always: the suites build every remembered answer again and compare (`QA_VERSION_MEMO_CHECK=1`, set by `tests/helpers.py`,
  never in production), and `tests/test_version_memo.py` drives generated boards through events and the clock across every turn.
  The fragment, the page and an open Archive's print are built as before. A new comparison of the clock in a build that can change the
  version adds its turn to `view.clock_turns`.
- **The service reads the board while a page asks.** A poll that finds the board due (a minute, `fresh.BOARD_EVERY_S`, after its
  latest try) has the refresher read it behind the request, with the view's steps (`Refresher.on_poll`, built on the refresher's one
  read at a time per project). A claim kept per project in memory, under the refresher's lock, lets one poll in a period queue the read,
  however many pages ask and on whichever of the 8 threads; with a read running nothing is queued. There is no timer thread: with no
  page asking no read is made, and the last read is the one the last poll queued. While the board does not answer, the service waits
  before trying again as long as the board has been failing (60, 120, 240 seconds, then every 300, `fresh.BOARD_BACKOFF_CEILING_S`);
  the first good read brings it back to the minute.
- **What an open page costs the board.** A warm refresh is **5 + k** board calls: who the key is, the three labels' ticket lists, the
  agents, and one comment read for each of the k tickets that need theirs read (above); **4 + k** on a board with no `fdr_question`
  label; a cold one adds the labels and the project names. On an idle board k is the safety net's share only: each of the T waiting
  and planning tickets is read once in 15 to 30 minutes, about **T × 2.7 an hour**. An open page in front makes about 60 refreshes an
  hour, so an idle board costs about **300 + 2.7 × T** calls an hour, and a busy one about **300 + 60 × (tickets moved a minute) + the
  safety share**. Measured on the fake board, an hour with the page asking: 3 tickets idle, 306 calls (60 who, 180 lists, 60 agents,
  6 comment reads); 13 tickets idle, 331 (31 comment reads); one ticket gaining a comment every minute, 364 with 3 tickets and 389 with
  13. Before this (W-H7 as first merged) the same idle hour was 480 with 3 tickets and about 1,100 with 13. Add, while a pressed ticket has
  a section, one read of the runs and one read of each pressed ticket that left the lists, a refresh (about 60 + 60 an hour each);
  a held press's ticket has its comments read at every refresh (60 an hour) until it settles, besides W-H4's own reads of that one ticket
  (at most one in 5 seconds while the page shows the hold). The apps' status addresses are asked in the same refresh (two GETs per app,
  not the board). With an Archive shown (W-H11), its list at most once in 5 minutes (see "The Archive"). The lanes' read (W-J4), at every
  refresh of every project since W-J16, adds 2 calls, the open list and the goals: **120 more calls an hour**, and on the live board's 29 open tickets about 153 KB a
  refresh, about **9 MB an hour** (see "The lanes' tickets"). Drawing the six-lane board, opening a card and pressing from a
  card add no call: they are drawn from what is kept, and a card's press is today's post (W-J5, measured with `counts`). Any number of pages of the project in front: the same, one read a minute.
  An open, a reload or a section's ask adds a read only past the floor (W-J8, "A floor under what a request can cost"). A hidden
  page, a closed overlay or no page: nothing. A board that is down: at most 12 tries an hour, about one call each (who the key is).
  The pull-request step rides the same reads, so while a page asks it runs as it did on an open, at most every 10 minutes: when a
  registered repo has a pull request, one board read of each waiting and planning ticket's branch (`GET issues/<id>`), about 6 an hour
  per ticket; and on the git host, up to 5 pages per repo, about 30 calls an hour per repo at most (one a minute per repo while it fails).
- **Drawn in place.** When the version or the ages period moved, the page fetches `GET /view/board?tab=<the tab on view>` (keeping
  `frame=1`): the same templates' board part (`_board.html`), with the version it is of. Each unit (a ticket's article, the New Ticket
  box, the notes on tickets no longer waiting) and its block of notes and buttons carry `data-qa-fp`, "<print without ages>.<whole print>".
  The page keeps every unit whose print is the same, draws a changed head around its block (the block stays, with any focus in it),
  replaces a changed block, adds the new units where the fragment has them and takes away those that left. The tab row is updated in
  place: counts and labels in the same links, a new tab where it belongs, a tab that has gone taken away. The tab on view stays; when
  it has gone, the page shows the tab the service would open (the one whose ticket has waited longest), puts it in the address and says
  so. Nothing is drawn by the script itself: everything inserted is the service's own escaped HTML. A sentence a press or a note came
  back with stays when its block is drawn again. The scroll position is kept: the focused element, or the first unit in view, is where it
  was.
- **Never under him.** A unit is not drawn while he is in it: text in its notes box (or any box he changed), focus in its notes box
  (`busy(section, {focus: true})`), a press or note of it in flight, an opener of it open, or the focus anywhere in it except on the
  summary of a closed opener (W-H7 fix 4): closing an opener releases its unit even while the focus stays on that summary, and the unit
  is drawn with the focus on the same opener's summary, which stays where it was on screen. The same holds for a unit that goes rather
  than being drawn again (a ticket that left, an archived ticket that left the Archive): focus on a closed opener's summary, or resting
  on a result sentence, does not keep it, and as it goes the focus is handed on, never dropped to the page: to the title link of the
  ticket after it (which takes its place), else of the one before it, else to the link of the tab (in the Archive, the sub-tab) on
  view. A unit held back is marked on itself (`data-qa-newer`, drawn as a dashed outline): no line is put in it, so marking and
  releasing move nothing in it, its summary included, at any scroll position. The foot bar (below) says how many are held back and
  carries the one button, **Show the newer state**, which draws every unit held back at once and puts what he typed back in the box
  of the same name, with the focus in the unit he was in last (with no such box any more, what he typed is shown at the top of the
  unit, to copy). Otherwise a unit is drawn when he leaves it: focus leaving with the box empty, the send completing, the opener
  closing. **A unit with a press or a note on its way** (W-J9) is not drawn under it either, and is not said to be held back (its block
  says it is on its way; the bar's button does not draw it): its newer state is kept and drawn when the answer comes, or, after a
  failure that leaves his text in the box, it is then marked held back like any other. An age alone never marks a unit. A ticket that left while he was typing in it keeps its section, which says after its
  block of notes and buttons (never above its summary): "<the ticket> is no longer waiting for you. What you typed is still in the box: Save
  note keeps it as a draft, shown under "Notes on tickets that are no longer waiting" beside the New Ticket box, from where Notify the
  team can still send it to the ticket." A ticket that moved to another tab while he was in it stays where he is, held back; the ask
  after he leaves it puts it in its own tab. A tab whose last ticket left while he typed stays until he is done. The chat panel is outside
  every unit and is never touched. **Save note there** (W-H7 fix 3): the service keeps the draft and answers at the top of the page as
  before, its sentence marked `data-qa-draft-saved`; the page then says it in the section he was in, with the focus on it, the box
  gone (its words are the draft now, so nothing is left to lose and nothing to save twice), and a button, "Show Notes on tickets that
  are no longer waiting", that shows the Planning tab and moves the focus to that block. The section goes when he leaves it, and the
  live line then says where the note is kept. A save the service did not keep (a refusal) leaves the box, its words and the section
  as they were. Without script the post comes back to the top of the tab it was made on, where the sentence is.
- **Held presses** keep their own, faster watch (5 seconds, then every 10): while it runs the refresh never replaces a block marked
  `data-qa-pending="held"`, so its once-only sentence ("Sent, with your note.") is said by that watch and then kept through later draws.
  After that watch has run out (W-H7 fix 4) the held line says "This page no longer asks the board about this press by itself; it keeps
  looking for changes, and will show here how the press ended." (W-H4's "reload" sentence again once the page stops asking: signed out,
  the overlay closed), and a draw whose fragment has the press settled asks for that block as the held watch does
  (`/section?key=...&held=1`), so it is drawn with the same words, landed or not; a block he is in is tried again at the next ask.
  The fragment says nothing once-only (no `tell_once`, no kept result sentence). A block drawn with `data-qa-pending` starts that watch.
  A block the watch drew from an answer, answered the same again, is left as it is: nothing in it is rebuilt at each ask (W-J13).
  While the page asks by itself it shows only its own held line: the block's own "Reload this page to ask the board again." is hidden
  (put in a `[data-qa-reload]` span by the script; the template and the page without script are unchanged), and shown again when the
  page stops asking (W-H7 fix 5). Not in front, the held watch asks nothing either (below).
- **Two status lines, each true whenever it is shown** (W-H7 fix 1). The live line (one polite live region) says an event once: what a
  draw changed, in one sentence ("1 ticket arrived and 1 left.", "1 ticket is held back while you are in it."), and a state beginning or
  ending ("The board has stopped answering…", "The board is answering again.", the same for this service, signed out). It says nothing for a poll that brought nothing or a draw of ages only. It is cleared, silently, a minute after it was said
  (`fresh.SAID_KEPT_S`), and at once when a section it said was held back is released, so it never stays as a present claim; signed out
  stays, as it stays true. The held line, not live, says what is held back now ("2 tickets are held back while you are
  in them."), counted from the page each time a section is drawn, marked or released, and is empty when none is; correcting it is not
  announced. While the live line is saying that same thing the held line leaves it to it, so the bar says it once; when the live line
  is cleared the held line carries it, silently. Focus resting on a result sentence (where a press or a note puts it) holds nothing
  back: the section is drawn and the focus stays on the same sentence. The two lines sit in a bar fixed to the foot of the window
  (`[data-qa-lines]`, styled in `_refresh.html`; W-H7 fix 5), one short line with the Show the newer state button after it while
  something is held back (the button wraps under the sentence on a narrow window): they take no height above the content, so what he
  is in or reading does not move on screen when they appear or go, even at the top of the page, where scrolling could not make up for
  it. Empty, the bar has no height (the live region stays rendered); the heard line stays under the heading. `view.js` measures the
  bar's real height whenever its words change and on a resize, and gives it to the page's rules as `--qa-bar` on the root element
  (set through the style object, which the policy's `style-src-attr 'none'` allows; no style attribute is written in markup): the
  scroll padding is that height and a little more, so whatever the keyboard moves to is scrolled clear of the bar at every width, in
  the overlay too; the board chat's button and panel sit that much higher, above the bar; and the room kept under the content is the
  tallest the bar has been (`--qa-bar-room`), which never shrinks, so nothing moves when the bar goes. A bar that grows over the
  element that has the focus, or the focus moving to an element under the bar (a browser brings a text box's caret into view, not the
  box), scrolls the page until that element's foot is 8 pixels above the bar. The button's place in the keyboard's order is where
  the bar is in the page, after the heard line under the heading; pressing it puts the focus back in the unit he was in.
- **No age is claimed while the page does not ask** (W-H7 fix 3). While the page asks, the heard line and the head's "Read N ago." are
  the service's words of the last answer (every 20 seconds), and the sections' ages are drawn again at least every 5 minutes. When it
  stops or cannot ask (signed out, this service not answering, the page not in front), every line that says an
  age (the heard line, the head's "Read N ago.", a pull request list's age, a place's "as of N ago") is replaced by words true without a
  clock ("Read earlier; may be old.", "…, as of some time ago."). These, and the heard line's words for a hidden tab, are no longer
  than what they cover, so a tab hidden and shown again wraps no line and moves nothing. A halt (signed out, an earlier version of
  the service answered) is said once, in the foot bar, which stays and carries the sign-in link; the heard line is covered as the
  other lines with an age are and does not say it a second time (W-J7). An answer puts them back and the draw after it gives them afresh.
- **Hidden, closed, failing, signed out.** A hidden tab cancels the next ask and asks again at once when it is shown. Hidden, the heard
  line says "Not asking while hidden: this may be old."; only from its coming back until the first answer does it say "Asking again:
  this may be old for a moment." (W-H7 fix 4; both one line wherever the service's own heard sentence is). Hidden, the page makes no
  request at all, with no exception (W-H7 fix 5 and the security pass): the held and pending watches keep their next ask instead of
  making it, and make it at once when the tab is shown again, so time hidden uses none of their asks; an answer that arrives after
  the tab was hidden starts nothing further (no board part is fetched or drawn, no held press asked about), and the ask on coming
  back draws afresh; and the Archive's short retries (a list or a rundown still being read) and its next ten wait the same way. The held line says "This page has stopped asking the board about this press while it is not in front, and will
  ask again when it is." (after the held watch has run out: "This page has stopped looking for changes while it is not in front; when it
  is, it looks again and will show here how the press ended."). In the bubble's
  overlay the frame's visibility follows the tab; closing the overlay posts `qa:close` (already), on which the page stops asking, the
  held watch included, and the frame is removed; opening it again loads the view afresh. When this service does not answer, the page waits twice as long each time
  (40, 80, then every 120 seconds, `fresh.BACKOFF_CEILING_S`), says it could not reach the service, draws nothing and keeps everything;
  the first good answer brings it back to 20 seconds. Signed out, both addresses answer 401 with `{"signed_in": false}` (never the
  redirect a `fetch` would follow): the page says so once, with a sign-in link in a new tab, stops asking, and keeps everything typed.
  Whichever of the page's own asks hears it first counts: the poll's 401, a held or pending watch's answer (a 401, or the sign-in
  page its `/section` ask was redirected to, which `fetch` follows: `response.redirected` with a `/signin` address), or an Archive
  retry's 401. Every one of them then stops at once (the poll, both watches, the Archive's retries: no further request of any kind),
  and a held press says W-H4's "This page has stopped asking the board; reload it to ask again." with the block's own "Reload this
  page..." shown again, so nothing on the page claims to be asking beside the signed-out sentence.
- **Two projects.** The version, the claim and the reads are per project (the Host header); one project's pages never cause or see the
  other's reads.
- **Who can make the service read the board.** Only a signed-in poll: signed out, with another project's session or with a made-up
  one, both addresses answer 401 before anything is looked up or queued, however due a read is. Signed in, any number of polls in a
  period queue one read: the claim holds even when a read broke before it kept anything, and a read still running is not followed by
  a second. The fragment queues nothing. Both answers are `no-store`, carry the page's policy, and are built for the person asking
  (a user who may only look gets no form and no token). The `tab` asked for is only looked up, never echoed.
- **Not proven without a real browser:** the scroll anchoring against the browser's own (CSS scroll anchoring may already have moved the
  page; the script then measures nothing to move), `toggle` heard on the capture phase, the frame's visibility following the top tab,
  and a screen reader saying the region's sentence once. `tests/js/refresh.test.js` runs the real `view.js` against the service's own
  pages and fragments (`tests/js/fixtures`, checked against the templates by `test_refresh_fixtures.py`) in a stand-in document.

### The Archive

W-H11; part of the view always, with no switch (W-J15, the user's ruling of 2026-12-10). It takes the place of W-H9's "Rundowns to read" section and its "Rundown read" press, which
this item removed (a stored `rundowns` switch row is deleted at start as any undeclared switch is; the `rundown_list` table a store kept by
that version holds is left unused). The user (2026-12-04): "a better thing to do with accepted tickets is to slip them into an archive
subtab where the most recently one that was accepted lives there at the top of the list... inf scrollable with pagination on the scroll
10 additional items at a time... and then i would have the inherent ability to re-open tickets by adding comments and clicking send to
team even if it was already finally accepted." The rules are in `qa/archive.py`, the page's part in `qa/archive_page.py`, the requests
in `qa/handlers/archive.py`, the templates `_subtabs.html`, `_archive*.html`.

- **Two sub-tabs under the tab row:** Board (the tab's board, or its stacked list, shown first) and Archive, with no count (renamed from Waiting by W-J16, ruled 2026-12-11; the address keeps `sub` absent or `archive`). The choice is in the
  address beside the tab, `/?tab=<id>&sub=archive` (`/?frame=1&tab=<id>&sub=archive` in the bubble's panel): a reload and a link land on
  it. `sub` is only ever compared with `archive`; anything else is Waiting, and what is written back is the service's own word. Every
  tab link, the hidden `sub` field of each form of the Archive (and of Run it again), and the redirect after a note, Notify or Run it
  again without script carry it. The tab's count stays the count of waiting tickets. The sub-tabs are plain links (a labelled
  `nav`, `aria-current` on the chosen one); with script a click shows the other one in place, as a tab click does: the waiting tickets
  stay in the page, hidden, with anything typed in them, and a tab's Archive is fetched the first time it is shown. With the Archive
  open, a tab click shows that tab's Archive in place.
- **Which tickets, and which tab.** The Archive of a tab is that board project's closed tickets (status `done`). Each row is checked on
  its own word: `done`, its identifier with the registration's prefix and, when it names a company, the registration's. A ticket is in
  the tab its board project gives it, by the rule of the waiting tickets (`tabs.tab_of`): the **Planning tab has an Archive** (the
  Planning project's closed tickets), and **"Project not known"** holds the closed tickets with no project, or one the board gives no
  name. A board project with nothing waiting has a tab (counting 0) once the kept Archive holds one of its tickets; its Waiting
  sub-tab says that nothing of it is waiting and that its closed tickets are under Archive. An address that opens the Archive of a board
  project the board has named (`/?tab=p-<id>&sub=archive`) lands on that project's own Archive even before its list is first read
  ("being read"), never on another tab's.
- **The list: one board call, bounded at 200.** `GET companies/<id>/issues?status=done&limit=200` (`Board.closed_tickets`,
  `archive.LIST_BOUND`), for the whole company. The board is known to take `status` and `limit` (and `labelId`) on this call, with
  `limit=100` seen working on a real board; it is **not** known to sort or to page a list call, nor whether it honours 200. So which 200
  closed tickets come back is the board's choice; the service sorts them by `completedAt` (else `updatedAt`), newest first, keeps them
  in the project's store (`archive_list`), and pages from what it keeps. A board that sends more than 200 is cut at 200 after the
  sorting, so the newest accepted are the ones kept: what is kept, paged and counted is never more than 200. When the board gave 200 or
  more, the end of the list says it may be cut. With a row naming a board project whose name is not known, one more call reads the project names.
- **When it is read.** Never in a request: behind a page that shows an Archive (an open with `sub=archive`, a tab's Archive fetched,
  the open view's poll naming an open Archive) when the kept list is 5 minutes old (`archive.LIST_EVERY_S`), and right after a note is
  sent from it; a read that failed leaves the last list, said under the heading, and is tried again by the board's own back-off (W-J20,
  `fresh.backed_off_wait`): as long after its latest try as it has been failing since the last good read, at least a minute
  (`LIST_RETRY_S`), at most five; a good read brings it back to the period. A list never read is tried once a minute, as the board's own.
  The first open with nothing kept says the Archive is being read: with script it fills in place when the read lands (asked again after
  1.5, 3, 6, 12 and 24 seconds: `archive.RETRY_MS`, given to the page by the service), without script at the next load. So the list call is **one per 5 minutes while an Archive is shown,
  plus one after each note sent from it**, not one per ten shown: paging costs nothing.
- **Ten at a time.** The first ten, then ten more each time the list's end comes into view (an IntersectionObserver on the foot of the
  list): exactly one load per reach of the end (a reach while one is in flight is ignored), the new ten added after the last one from
  the service's own escaped HTML (`GET /archive/items?tab=<id>&after=<key of the last>&count=<how many are shown>`), nothing above
  them drawn again, and the focus left where it was. The end is watched afresh once the new ten are laid out: still in view, it loads
  once more; pushed out of view, it waits to be reached again. Without script the foot is a link, **Show 10 more**, to the page with
  ten more (`&shown=20`, landing on the first new one); `shown` is a whole number from 1 to 200, rounded up to ten, and `count` one
  from 0 to 200 (see "Text from outside": anything else is 400 in words). The end
  of the list says so: "That is the end of the Archive: 25 closed tickets."
- **Each archived ticket** shows its identifier linked to the board, its title, when it was accepted ("Accepted 2026-12-01 10:00 UTC, 3
  days before this was drawn": a date and an age measured to when it was drawn, never one that runs on), and its pull requests by the
  prefix rule (`MOS-66-...`); the branch the board holds is not read for a closed ticket.
- **Its rundown, when opened.** Each ticket has an opener, "The Lead's rundown on ...". Opening it fetches `GET
  /archive/rundown?ticket=<id>`, whose id must be one the kept Archive of THIS project holds (else 404). A rundown kept for the ticket
  as listed now is drawn at once; otherwise the request asks for it and answers that it is being read, and the Archive's step reads the
  ticket's newest 20 comments behind it (**one comments read per ticket opened**; two opens before it lands make one), takes the newest
  live one an agent wrote, redacts every secret of the project, cuts it at 20,000 characters, and keeps it (`archive_rundowns`) with the
  ticket's `updatedAt`. The page asks again (1.5, 3, 6, 12, 24 seconds) and draws it through `markdown.render`. It is read again only
  when opened after the ticket's `updatedAt` moved (a new comment moves it). A read that failed is said in the opener ("It could not be
  read: ...") and is tried again only when the ticket is opened a minute or more after it (`archive.RUNDOWN_RETRY_S`): a board that is
  failing is not asked once per open, by anyone. Without script the opener holds a link that loads the page
  with that ticket opened (`&open=<identifier>`, looked up among the listed tickets), which asks for it; the next load shows it.
- **Send to team.** Each archived ticket has the note box of every section, Save note, and **Send to team**, which is Notify the team
  on this ticket: the same gate (the form token tied to the session, the Origin, a signed-in user) and the same presser check (a
  presser, as for Notify), what is typed kept as a draft first, and the drafts posted as ONE comment on the ticket: first line `QA notes`,
  the notes quoted, then the `By:` and commit lines. It changes nothing else: no label, no status, no assignee (the real side sends one
  read of the ticket and one `POST issues/<id>/comments` with only `body`, and for a ticket an agent holds one read more after it, below). Before it, the ticket is read fresh: it must be this
  project's (prefix and company), or nothing is sent and the drafts stay; found no longer closed (someone reopened it), the note is
  still sent, as what was asked, and the answer says it is now an ordinary note on an open ticket. It is recorded as every note is (the
  drafts go only when the board took the comment; what was posted is shown under the box), and who sent it on which closing of the
  ticket (`archive_sent`). A board that does not answer: the drafts are held, marked as possibly sent, and sent again only by the
  person's Send again, never by themselves (the rule of every note). A note that went with a press the board has not answered (an
  Accept whose answer was lost, on a ticket the board did close) is shown in the archived ticket's block under its round, and Notify
  there is refused as it is in the round itself until the press settles: it is on its way in the press's comment, and is never sent a
  second way. A note written in the Archive meanwhile is its own, and goes. Send again and Discard these notes answer in that ticket's own
  block, in place (with script) or back at it (without), even when the read the send asks for has already taken the reopened ticket out
  of the list: the block is drawn from the ticket as the post found it, saying "Sent to the team by ..."; without script, a ticket that
  has left the Archive by then has the sentence at the top of its Archive. Beside the box one sentence, written in one place
  (`archive.SENDING_SAYS`), says that it posts the note on the closed ticket, changes nothing else, and that by the board's rule a
  comment on a closed ticket reopens it for the team, and if this board does not, the ticket stays marked as sent.
- **After a send** the ticket shows "Sent to the team by <user> on <when>" while the Archive lists it on that closing; the list is read
  again behind the answer, and a ticket the board no longer has `done` leaves the Archive. It appears among the waiting tickets when it
  next carries a waiting label, the note sent from the Archive shown in its block as "Sent from the Archive <when>" (from what the
  service posted, kept a day) until the ticket's comments as read hold it, and then among the notes already sent, once. (The fake board
  records a comment it is sent as a write, not as a comment on the ticket: there the note is shown from what was posted.) That a comment reopens a closed ticket is the board's rule
  ([`paperclip-mode.md`](../docs/dev_framework/paperclip-mode.md) §"After the ticket is closed") only for a ticket with an assigned agent
  (Paperclip v2026.1207.0: it moves to `todo` and wakes that agent; a comment on a closed ticket nobody held was seen posted live, the
  ticket left `done`). Every ticket the cycle closes is held by the Lead. A ticket that is not reopened stays in the Archive marked as
  sent; the service never changes a ticket's status. The view neither shows nor changes `fdr_review_pending`.
- **The answer says whether the board reopened it** (W-J21). After a note went on a closed ticket an agent holds (or whose row does not
  say), the ticket is read once more (`archive_handlers.reopened`): with a status other than `done`, the answer is "Sent to the team: 1
  note on <id> as one comment. The board reopened it for the team: it leaves the Archive and comes back to the board." in place of
  "Nothing else on the ticket was changed."; still `done`, or that read failed, the answer is as before (never "not confirmed": the
  note went). One nobody holds is not read again (the comment does not reopen it). The read after is made only when the board took
  the comment (a user who may only look, a post with nothing to send, a refused or unanswered comment and a replay make none), is
  believed only of this ticket (confirmed as every single read is, `section.confirm_ticket_row`: this board's number, this company,
  and the identifier the note went on), and has a read's own time (`section.board_for_reread`, 5 seconds), so the answer to a note
  that has gone waits on it no longer than that.
- **A closed ticket nobody holds** (W-J15: its row SAYS so, `assigneeAgentId` null or blank, kept with the list, no call more; a row
  with no such key, or one that is not text, is "not known" and drawn as held: `archive.holder_of`). Beside its box
  `archive.UNHELD_SAYS` stands in place of `SENDING_SAYS`: the note is posted on the ticket; nobody holds it, so nobody is woken and it
  will not come back to the waiting list by itself. After Send to team the answer adds `archive.UNHELD_SENT` ("Nobody holds NTH-110, so
  nobody was woken and it stays closed: ..."), from the fresh read of the ticket the send makes anyway; the box drawn in that answer follows the same read, whatever the kept list
  said. A held ticket's words are as before. A list kept before W-J15 does not know who holds its tickets: they are drawn as held until the next read of the list.
- **Drafts.** A note saved in the Archive is a draft of the round `archive`: it is in that ticket's box in the Archive, follows the
  ticket like any round's ("written in the Archive of ...", with Notify the team) when it is waiting again, and is under "Notes on
  tickets that are no longer waiting" only when the Archive does not hold the ticket (it has left it, or the list has not been read).
- **The open view keeps it current**. The poll names the open Archive (`/view/version?tab=<id>&sub=archive`)
  and its answer carries `archive`, a print of that tab's first ten and their sent marks. When it moved, the page fetches the first ten
  and draws again each one nobody is in; a new one is put where the service has it; one that left the Archive goes, or, while he is in
  it (text, focus, its opener open), stays marked as having left until he leaves it. Below the first ten nothing is drawn again.
  Nothing else is read for it: the list on the poll is read only when it is 5 minutes old.
- **What it costs the board** (the one cost; measured with the try harness's `counts`, W-J15). Since W-J19 a board shown makes the
  list's read due as an Archive shown does (its Complete lane is drawn from it: "The Complete lane", below): the two share one kept
  list and one floor, so showing both never costs two reads.
  An Archive or a board shown: one list call (plus the project names when one is new) when the kept list is 5 minutes old, and one
  after each note sent from it, so at most about 12 an hour while it is open, however many tickets are paged; one comments read per
  ticket opened whose rundown is not kept for it (at most ten side by side, and for a ticket whose read fails, one a minute at most);
  Send to team, the board calls of one send: on a ticket nobody holds, one ticket read and one comment (as before W-J21); on a ticket
  an agent holds, or whose row does not say, one ticket read, one comment and one ticket read more (before W-J21: one read and one
  comment); either way the one list read behind it, as before. A send that posts no comment costs what it did: the read after is
  made only once the board took the comment.
- **Two projects:** the list, the rundowns, the notes, the drafts, the sent marks and the switch are per project; a ticket id of one
  project is refused on the other's addresses.
- **Not shown without a real browser:** the IntersectionObserver's real timing and the real scroll geometry (the tests fire a stand-in
  observer by hand), that the end watched afresh after ten arrive reports its true state, and the keyboard walk of the sub-tabs with a
  screen reader. `tests/js/archive.test.js` runs the real `view.js` against the service's own pages and fragments (checked by
  `test_archive_fixtures.py`).

**Trying it.** With the try harness (see "How to try it" under Developing): its standard data has 25 closed tickets with rundowns on one
project (two board projects among them) and 12 on the other, a pull request on a waiting ticket, and a board that reopens a closed ticket
on a comment on one project and one that does not on the other. The view keeps it current.

### The Start press

W-J1; no switch since W-J14.

- **Not started.** A new ticket is not built until a presser presses Start. `fdr_start` is one more wanted label: its
  id is asked for with the others (asked again within the hour when the board has none, as a missing waiting label is; asked at once on
  a service's first read of a list kept without it), and its list is read beside the waiting labels' lists, one more call a read. A board with no
  such label has no such tickets: nothing is drawn and nothing is said. Such a board costs one `labels` call an hour, which before W-J14
  only a board with a waiting list empty at that read was asked. **For the installer:** after a board first gets the label, Start tickets
  show within an hour, or at once after a restart, or sooner, at the second refresh after the open list first
  holds a ticket carrying a label of that name (its card says "Its Start button will be here when this page has next read the board."
  till then): the labels are asked at the lists' next read, once for that label id (`Refresher._start_seen`), and a label ask that fails
  then is the hourly one again. A failed or refused label ask leaves the kept ids in use and the page as it was. Each ticket carrying it (in the registered ticket prefix, and
  not already waiting in a QA round) is drawn in its board project's tab in a stage "Not started", before the QA stage, and counted in
  the tab's number. Its comments are not read: the section shows the title, the `**What:**` summary, how long it has waited (its stay
  under `fdr_start`, as the waiting labels' stays), and, when the list row's `blockerAttention.unresolvedBlockerCount` is above 0 and its
  `reason` is `active_dependency` (a blocked-by link; a row with no `reason` at all counts as one), "It waits on
  <`sampleBlockerIdentifier`>, which is still open. Once started, it begins by itself when that one closes." A ticket waiting on an open
  child (`reason` `active_child`) is counted there too, but the child is not in the single read's `blockedBy`, so the press starts it:
  nothing is said of waiting for it.
- **The press.** One form, as every press: the optional notes box, Save note, Notify the team, and **Start**. The post passes the same
  gate and presser check as every press (a viewer sees the stage and no button). Like the others it is recorded, pre-checked, locked per
  ticket, held by its stay token (`view.stay_token`, one press from two tabs), and settled by W-H4's and W-H15's rules. It reads the
  ticket fresh (`GET issues/<id>`) and decides by that read alone (`presses.open_blockers`, used by `presses.decide`): an entry of
  `blockedBy` is open unless its `status` is `done` or `cancelled` (one whose status the read does not say counts as open; a read with
  no `blockedBy` list, or with an entry in it that is not a ticket's row, refuses the press in one sentence and sends nothing). A
  blocker is named, here and in the list row's `sampleBlockerIdentifier`, only by what reads as a ticket's identifier
  (`wellformed.ticket_name`: a prefix, a dash, a number); anything else is "a ticket" or "another ticket", so nothing else the board
  sends for another ticket is kept on the record or put in a sentence of the service's. The update carries the comment (first line `Start`, his notes
  quoted, the closing lines) and the labels without `fdr_start`; with no open blocker it also sets `in_progress` and names the present
  holder again (a ticket with none is refused, as a planning ticket is); with one open it sends no status and no assignee, so the board
  keeps the ticket as it is and starts it by itself when the blocker closes. The status the ticket had decides nothing. A fresh read
  that finds `fdr_start` gone sends nothing: "<ticket> no longer carries fdr_start: it has already been started or moved by another hand.
  Nothing was sent; a note typed here is kept as your draft." (and, when a read since has taken the ticket off the list, "That ticket
  no longer waits for Start: it has already been started or moved by another hand. Nothing was sent.", with the draft sentence when a
  note was typed); no press is recorded. The answer says which outcome: "fdr_start is cleared and the ticket is in progress with its
  builder." or "fdr_start is cleared. <blocker> is still open, so the ticket stays as it is and begins by itself when that one closes."
- **What it did is kept on the record** (W-J1 fix-1): the press row's `waits_on` column, a JSON list of the open blockers the fresh read
  named, `[]` when it wrote `in_progress`, null for every other press and for a Start recorded before the column (`presses.start_waits`).
  Everything that says the outcome later reads it, never a stored sentence.
- **After it.** The ticket keeps its section with the press and where it is, as a pressed ticket does, listed still or not. Where a
  Start ticket stands is said at the top of its block of notes and buttons (`view.start_stage`), which the press's own answer draws
  again: "Not started." (with the open blocker) before, and "Started." or "Start pressed while it waited on <blocker>." once the press
  stands, never "Not started." then; how long it waited is no longer said. The line is as of the press, like the outcome: it is drawn
  for a day, and it stays true when the blocker closes in it. The press line adds, on every draw: "Started: fdr_start was cleared and the ticket set in progress with its builder." or "fdr_start was cleared and the
  ticket left as it was: when Start was pressed it waited on <blocker>, which was still open, and it begins by itself when that one
  closes." Both are said as of the press. When the blocker closes and the board starts the ticket, the "where it is" line, from the
  board's runs, says so ("Waiting for <agent>, next in line.", "Being worked on by <agent> for ..."). With no run on it: for a Start that
  left it waiting, "No run is working on this ticket or waiting for it, as it should be: when Start was pressed it waited on <blocker>,
  which was still open, and it begins by itself when that one closes." (also in the first five minutes, in place of "Handed on");
  for one that wrote `in_progress`, the ordinary "Nobody is working on this ticket ... something has gone wrong."
- **Held, and the comment that never came.** Held like any press. When the update landed and its comment did not (the board's two
  writes), W-H16 holds for a Start that wrote `in_progress`: a read with the ticket in hand that finds `fdr_start` gone and the ticket in
  progress records it done with its remark, its section and "where it is" kept, saying "Start itself landed on <ticket> (fdr_start was off
  it and it was in progress when it was read, as the press sets it), but its comment did not reach the ticket, so the notes that went
  with it are your unsent drafts again; nothing was posted for them.", the notes shown there as his drafts. The board step reads such a
  ticket itself for this (one more call, only while a Start that wrote `in_progress` is held and its label is gone from the list). A
  Start that wrote no status (a blocker open) set only the label, and the label gone alone is W-H15's own case, which the service cannot
  tell from another hand's: it is recorded as not having reached the ticket, the notes come back as unsent drafts and are shown with
  that sentence under "Notes on tickets that are no longer waiting" (the Planning tab). Never posted by themselves. Such a Start that
  carried no note has no note to say it by: the top of that block says "Start on <ticket> could not be confirmed: its label is off the
  ticket but its comment did not reach it." to the person who pressed, for a day from when it was recorded, while the ticket is shown
  nowhere else, as W-H15's taken-back sentence is (Start only; the other presses are as they were). Because the ticket's section has
  then left the tab he pressed in, the head of the board (above the tabs, so on whichever tab he is) says the same sentence to him for
  that day (`view.lost_starts`), and, when a note of his for that ticket is kept, "What you wrote for it is your unsent draft again,
  under Notes on tickets that are no longer waiting in the Planning tab.", the block's name a link to it. Start only.

### The lanes' tickets

W-J4; on every project, with no switch, since W-J16 (W-J5 to W-J7 build the six-lane board on it). The service reads and keeps what
the lanes need (`lanes.kept_of(project)`), and the page draws them (W-J5, "The six-lane board" below). The per-label waiting lists
stay as reads: the presses go by them.

- **Two reads a refresh, behind the view.** A step of the refresh of its own, `lanes` (`refresh.LANES_STEPS`), in the view's steps
  (`refresh.view_steps`) and the poll's, at every refresh. It runs last, after every step of today's, so a board slow, silent or refusing for
  it takes nothing from them, and never in a first open's request (behind it). The status page and the Release Manager never read it.
  It is floored as the lists are (`fresh.FLOORED_STEPS`, W-J8). Side by side: the company's open tickets in **one list**,
  `GET companies/<id>/issues?status=todo,in_progress,blocked,backlog,in_review&limit=500` (`lanes.OPEN_STATUSES`, `lanes.OPEN_LIMIT`;
  500 live rows are about 2.6 MB, under the 4 MB a board answer may be), and its goals, `GET companies/<id>/goals`; then the board's
  project names, only when a row names a project not yet known (one the board's answer did not name either, such as an archived
  project, is asked about again only after an hour, `refresh.LABELS_RECHECK_S`, or when another unknown one appears). The label lists
  are read as before: see "What the one list costs" below. No ticket is read alone for the lanes.
- **What is kept per ticket** (`lanes.OpenTicket`, from the list row and nothing else): id, identifier, title; its board project; its
  status; its assignee's id (`assignee_id`) and whose it is, `holder`: that agent's name among the agents the board step reads ("" for
  nobody, and for an agent not among them); its labels' names; the open
  blockers and the one named (`blockerAttention.unresolvedBlockerCount` when its `reason` is `active_dependency`, or when the row gives
  no `reason` at all, as the Start press counts them, `waiting.blockers_of`; an open child, `active_child`, is no blocker, so such a `blocked` ticket with no label is stopped; that child is kept, `OpenTicket.child` (ruled 2026-12-11: the identifier `sampleBlockerIdentifier` names when `reason` is `active_child` and the count is 1 or more, "" for a name not in a ticket's shape, none otherwise), and the stopped card then says "It has an open child ticket, <identifier>. Nothing will start it by itself." ("It has an open child ticket. Nothing will start it by itself." unnamed), today's sentence otherwise; the name,
  `sampleBlockerIdentifier`, only in a ticket name's shape); its goal's id; whether a run is active (`activeRun` not null: its fields
  are unseen on a live board, so nothing else of it is read); the latest read of this service that saw a run active on it; its lane
  (`lanes.lane_of`, the spec's table, tested as a table); its tab (below); and how long it has been in that lane. **Two lane labels**
  on one ticket are a fault (the framework puts one on): what stops the work wins, first in `lanes.LABEL_ORDER`, `fdr_blocked`,
  `fdr_question`, `fdr_qa_2`, `fdr_qa_1`, `fdr_start`, `lead_review`, which agrees with today's page where it has an order (round 2
  over round 1, a QA round over `fdr_start`, any label over `lead_review`); the ticket names them all (`OpenTicket.lane_labels`,
  `several_lane_labels`), for the card to say so. Per read: how many rows came, whether the list came back **full** (as many as its
  limit: the board may hold more), the rows dropped as malformed, and the goals (id and title) with why their last read failed, if it did.
- **The lane goes by whose the ticket is, not by its status.** With no lane label, a ticket of a builder, of anyone else or of nobody
  is in the In progress lane whatever its status: `todo` and `backlog` as much as `in_progress` or `in_review` (the board sets those
  two by itself). The status decides one thing: a `blocked` ticket with an open blocked-by link is in Blocked. A `blocked` ticket with
  no lane label and no open link is **stopped**: it is in its holder's lane, and is known by its status (`OpenTicket.is_stopped`),
  not by a lane of its own.
- **Bounded** (`lanes.py`, "Bounded"). What the board sends is kept as data, never as markup, and never trusted for its size: an
  answer over 4 MB is refused whole (`transport.MAX_BODY_BYTES`); no more rows are read than were asked for (500: a board that sends
  more is kept as full); a title, a holder's, a goal's or a project's name is cut at 300 characters with a mark (`TITLE_MAX`); an id
  longer than 100 characters is not used (`ID_MAX`: the ticket's own id or identifier, and the row is malformed; its project's,
  assignee's or goal's, and it has none); a ticket keeps its lane labels and 12 others, each cut at 60 characters; 200 goals are kept;
  and of the board's project names only those a kept ticket is in. The store holds one row for a project, replaced by each read, with
  no history. Measured: 500 tickets as the live board writes them are kept in about 210 kB; 500 tickets and 500 remembered, every
  field at its most, in 2.3 MB of plain text (text outside ASCII is written as JSON escapes, up to six bytes a character: 14.8 MB at
  the very most), read back for a poll in under 0.05 s. Before these bounds one answer with a 1 MB title was kept whole.
  W-J20: the kept closed, waiting (QA rounds and Start) and planning lists cut a title by the same rule where they read it
  (`waiting.words`, `TITLE_MAX`, the same mark), so no kept body holds more of a title than this: 200 closed tickets with 5,000-character
  titles were kept in 1.03 MB, now 95 kB; a title within the bound is kept, and drawn, as before. No field is added, so an earlier
  version reads a list this code kept.
- **What the list row cannot say.** When a run last touched a ticket, and whether one ever did: the row carries only `activeRun`. So
  "not picked up" and "slow" (In progress six hours with no run) can be said only from this service's own reads, which see a run only
  while it is active at a read and only while a page asks: a run that began and ended between two reads is not seen. The one read that
  could say more without a read per ticket is the company's runs (`GET companies/<id>/heartbeat-runs?limit=n`, one call, the newest n
  runs only); it is not added.
- **How long in its lane** is this service's own first sighting of the ticket in that lane (the read's start), kept while each read shows
  it there and begun again when a read shows it in another lane or after it left the list, shown as "at least" from the row's `updatedAt`
  as it stood at that sighting, never later than the sighting (W-H12: entering a lane changes the ticket, so that time is no later than
  the entry, and a ticket first seen today has not waited "less than a minute"). A ticket today's page shows waiting in a round (a W-H10
  stay), in that round's lane, shows the wait today's page shows. A list that came back full ends nothing for a ticket it did not hold:
  a ticket kept before and not in a full list is not drawn (the board may have closed it) and is remembered (`Kept.absent`, at most a
  list's worth, the latest seen first), so that back in a later read, in the same lane, it is in the same stay; a list that is not
  full says the tickets it lacks have left, and forgets them. A sighting later than the read that carries it on (the service's clock
  was set back) becomes that read's start, so a wait is never less than nothing.
- **Whose.** The list is the company's, the store is the project's: a row is kept when it has the registration's ticket prefix and its
  `companyId` (when it says one) is the registration's company; nothing of another company is kept, and a kept read of another company
  (a registration changed) is not used, nor a kept ticket of another ticket prefix than the registration's now (`lanes.kept_of`).
  Every such open ticket is kept, in the tab today's view gives a labelled ticket (`tabs.tab_of`,
  `OpenTicket.tab`): the Planning tab, its board project's own (`p-<id>`, whether or not a repo names it), or the unknown tab ("Project
  not known") for a ticket with no project or one whose project the board gives no name, so a tab is one thing with a label or without.
  The board's project names are asked when a row names a project not known; when that read fails, such a ticket is in the unknown tab
  until a read names it. Two registrations of one company (one ticket prefix) keep the same open tickets: each ticket shows in both, as
  today's view shows a labelled ticket in both, and none is lost between them.
- **Malformed and outside text** (W-H12, W-H14): a row the board reader left out (its id or identifier cannot be used, or it is no
  object at all), or with no identifier, or a status that is not text, is dropped and counted, each one, so "how many came" is how
  many the board sent; a goal whose id cannot be used, or of another company, is not kept. Text is made well-formed in `board_http`.
- **The board failing for the two.** Each keeps its own last good value and its own reason. A list that fails leaves the tickets kept
  and keeps the failure beside them (the row's `problem` and `tried_at`; `read_at` stays the list's), and the goals of that read are
  kept all the same; goals the board does not answer leave the goals last read, with why in `goals_problem`, which is empty again
  after the next goals read that goes well, whatever the list did; goals it refuses (401, 403, 404) are none for this key. With no
  read kept at all, a failed list keeps only its failure. Neither is said on a page, and neither touches today's reads.
- **Kept** in the project's store (`open_tickets`, one row: the read as JSON, `lanes.Kept`), through a restart. A field added later
  with a default (as `tab`) is read from a body kept before it with that default, so adding one loses no lane stay; a body with a field
  this code does not know, or without one that has no default, is not used and is read again. The
  view's version (`/view/version`, W-H7) takes in what a lane would draw (each ticket's lane and card facts, the list's fullness and
  counts, the goals; never when a run was last seen or when a read was made), so it moves when a lane's content would, and a read that
  found nothing new does not move it. Nothing is drawn for such a move: the units of the page are unchanged (as with a label recheck).
- **What the one list costs, and why it adds to the label lists instead of replacing them.** The live board (v2026.1207.0, read
  2026-12-10): the open list held 29 rows, 153 KB, about 5.3 KB a row. Measured with the try harness (`--with w_j3 --board http`, north,
  a warm view read, `counts`, before W-J14, with `fdr_start` unread: a board carrying it reads its list too, one more call a
  refresh): without the lanes' read, 8 calls (who 1, label lists 3, agents 1, comments 1 for the safety net, the runs 1 and a
  pressed ticket 1); on, 10 (`open_tickets` 1, `goals` 1 added); the board step alone 6 both ways. Replacing the label lists with the
  one list (not built) would be 7: the 3 label lists less, so 1 call a refresh fewer than today and 3 fewer than adding (4 fewer on
  a board with `fdr_start`). It is not built because it would rework what today's page stands on, inside the board step: the stays
  (`stays.seen_in` takes every label list as whole, and a list cut at its limit could end no stay and would drop labelled tickets past
  the limit) and the label ids' checks (`confirmed`, the hourly recheck), which go by the label lists. And it risks a loss not yet
  known: a label list has no status filter, so if the board's label list holds a closed ticket still carrying a label, today's page shows
  it and the one list (open statuses only) would not; that was not read on a live board. **The saving it would bring is a claim**: 180
  calls an hour with a page open (60 refreshes × 3), and each labelled open ticket's row (about 5.3 KB) read once a refresh instead of
  twice.
- **What it costs since W-J16, on every project** (the try harness, `--with w_j3 --with w_j1 --short-periods`, north, `counts`;
  "before" is `bf33f26` with `lanes` off, what was live). One refresh (`read view`): before 9 calls (who 1, label lists 4, agents 1,
  comments 1, a pressed ticket 1, the runs 1); after 11 (`open_tickets` 1, `goals` 1 added; the comments the safety net spreads over
  refreshes, 1 to 3, are not the lanes'). An open page minute (one refresh: a poll makes no board call): the same, 9 then 11, so **120
  calls an hour more** with any page open, 0 with every tab hidden. An Archive shown: 1 `closed_tickets` call, before and after. A held
  press over its first minute (its watch reads its ticket and comments at each ask): 30 calls before, 33 after, the same 2 lanes calls
  and one comment read more; nothing of it is the lanes'.

### The six-lane board

W-J5, on what W-J4 reads and keeps; the only full page since W-J16, which removed its switch and the page drawn without it. The rules
are in `qa/lanes_page.py`, the page's part in `_lanes.html`, `_card.html`, `_card_act.html` and `_lanes_style.html`, the script's in
`view.js` (its W-J5 block).

- **Wide or stacked.** From 1100 CSS pixels wide (`lanes_page.WIDE_PX`, one media query the stylesheet and `view.js` share: six equal
  columns of about 160 px keep an identifier, a two-line title and a button readable, with no horizontal scroll; W-J19 added a seventh,
  Complete, in the same row), outside the bubble's window, each tab is a board of six lanes and Complete. Narrower, the page is the stacked list of the tickets waiting for him, exactly today's
  sections, the Not started stage included. **The bubble's window** (`frame=1`) is the same page, drawn by the same code (W-J16: no
  branch draws other content for it): the same sections, tabs and counts (the board's), sub-tabs, Start stage, presses and foot bar.
  Its one difference is a layout hook, the frame's body class `qa-framed`: every wide rule of `_lanes_style.html` is
  `body:not(.qa-framed)` inside the media query, and `view.js`'s one test of the wide layout (`wide()`) reads the same class, so the
  window is the stacked list at any width (the board is in its markup, `display: none`, as on a narrow page). What stays framed-only is
  the frame's own: the `frame=1` suffix on its addresses, links out of it with `target="_top"`, the body's room for the bubble, its
  Esc and close messages to the bubble, and the framing rules (CSP, cookies). There is **one set of sections**: today's, drawn once, laid out by CSS as the
  stack when narrow and, when wide, hidden but the open card's, which is laid out as a panel on the right over the board. Nothing is drawn
  twice (no second form, notes box or id), so widening and narrowing a window reloads nothing and loses no typed text and no open card;
  on widening, a section he is in becomes the open card, and on narrowing the focus moves from a card to its section's title.
- **The board of a tab.** Its head: how many tickets wait for him there, then the count by lane in the lanes' order ("on App: 3 to
  start, 1 to answer, 2 to try, 2 to accept."), a press not yet answered by the board said apart and not counted, and the New ticket link
  (to the Planning tab's New Ticket box). What is said of the open list (not read yet, came back full with how many, rows that could not
  be read). The six lanes, each a named region (`section`, its heading `h3`) with whose it is, its number, name and count as text, what
  fills it (labels by name), its cards longest-waiting first, "Empty: no ticket is in this lane." when it has none, and a closing line
  where the drawing has one and it is true of the cards (fix-1: none in an empty lane; the
  Blocked lane's counted from its cards, "One waits for your answer. The other waits for another ticket and starts by itself.").
  A card's lines are cut on screen after four (CSS line clamp); the whole text
  stays in the page and in the open card. A row of the open list whose status is neither open nor closed is counted among the rows that
  could not be read. A line under the lanes says how a lane is filled. What belongs to no project stays below, as before.
- **Which tickets, which lane, which tab.** Every ticket of the kept open list, in the lane `lanes.lane_of` gives it, and every ticket
  today's page has a section for: one waiting in a round is in that round's lane (`lane_of` with the round's label: the label lists are
  what its presses go by), one the open list does not hold is in its round's lane, a pressed one that left the lists is where the open
  list has it. A ticket is in the tab today's view gives it; a tab is shown for every board project with an open ticket. A tab's count
  is its head's: the tickets in his lanes by a label asking him (`fdr_start`, `fdr_blocked`, `fdr_question`, `fdr_qa_1`, `fdr_qa_2`),
  not pressed, not settling. `lead_review` and the Lead's unlabelled tickets are drawn "Accepted, Not counted". Since W-J12 a
  ticket counted for `fdr_blocked` or `fdr_question` has a section in the stack too (its team round's one line), in the Planning tab
  as in a project's (ruled 2026-12-11): there the one such ticket with no team round is the Strategist's planning ticket, which has
  Planning's own section. The count is the board's, in both layouts.
- **A card**, alike in every lane: the identifier (a link that opens the card when the ticket has a section, else to the ticket on the
  board, in a new tab), chips in words (Longest wait, Needs your answer, Slow, Not picked up, Stopped, Accepted, Not counted), the title,
  what matters now from what today's section already reads (the first line of the newest `## What to try`, else the `**What:**` line;
  "The Strategist asks: ..." on a planning ticket; no read of its own), two lane labels said in words, for a card waiting on a blocked-by
  link the ticket it waits for, where that one stands (its lane and holder, from the open list), and that it starts by itself (a Not
  started one: "Once started, it begins by itself when that one closes.", until a Start of it stands: pressed with that blocker open, and
  the lists not read again yet, it says "It starts by itself when that one closes." as it will in the Blocked lane), the
  holder on the team's lanes (its name, `FW_` left off, "Held by nobody", "a run is on it now", how long in the lane), how long it has
  waited, and his one button: **Start** or **Accept** (pressed from the card, below), **Open to try**, **Open to answer** (a planning
  ticket; W-J12: any other `fdr_blocked` or `fdr_question` one), **Ask the team** (a slow In progress one, W-J12). A press not yet answered shows "Accept sent <when>, settling. The board has not answered yet. Do not press again." in place of
  the button; one that stands, "Accept, pressed by <who> on <when>." A viewer sees the board and no press button.
- **What a card cannot know is not said.** "Not picked up" (an In progress card): only where the row's `startedAt` is null (W-J4 keeps
  it as `OpenTicket.started`) and this service saw no run on it (none active at a read, none in the runs it read); `startedAt`'s
  meaning was not read on a live ticket, and `lastActivityAt` is not used (whether a comment moves it is not known). "Slow": a card
  that has been In progress six hours (the time the card says it has been in the lane: one sent back from QA an hour ago is not
  slow, however old its last run) with no run now, whose last run known (a run the runs read names: it keeps every queued or running run and the pressed
  tickets' own, only while a pressed ticket has a section; else this service's own sighting of a run active) is six hours old
  (`lanes_page.SLOW_AFTER_S`); where neither knows, nothing. Not drawn, as nothing kept says them: "New on the board", "Second time in
  QA", where a ticket came from and its acceptance criteria. The phase (W-J6) is the chip after the identifier (below).
- **The open card.** A card's identifier and its Open button are links to the page with `card=<identifier>`: a reload and a link land on
  it, and without script the service draws that section open (`data-qa-open-card`), on its own tab. The address's `card` is looked up
  among the page's own sections and never drawn; anything else opens nothing. A press without script comes back to its section, drawn
  open with its sentence. With script the section is shown in place, no request made, one open at a time; Close (in the panel) and Esc
  close it, with the focus back on the card (on the board's head when its ticket has left) and the card gone from the address. The
  section is today's, unchanged. Close is a button of a GET form back to the tab, so it works without script too. Every open, a widened
  window's included, puts `card=` in the address with `history.replaceState`, as the tabs do: Back leaves the page, as before (fix-1).
  A click on the board outside the panel (the pointer down and up there; one that began in the panel does not count) closes it as Esc
  does, what he typed kept in its box; on another card's control that control acts too (an opener moves the panel, a press presses),
  so a card the panel covers is reached in two clicks (ruled 2026-12-10). Narrow and in the bubble's window nothing opens. An answer the
  service draws outside the section (the page's top: "That ticket is not in the list ...") to a press from a card or the panel is said
  there at wide width, with the focus, as a status (the service's sentences are `role="status"` wherever they are drawn; `alert` is
  only for this script's own "the request did not get through" notes); narrow, where today's page draws it.
- **Pressing from a card.** Start and Accept on a card are buttons of the section's own form (`form="qa-form-<key>"`), so the post is
  today's, with the section's notes box as it is: no press, record or sentence changes. With text typed in that box, or drafts kept,
  the card opens instead (the note is seen and goes with the press there). The block of notes and buttons carries its card's part in a
  `template`, and whenever the block is drawn again (a press's answer, the held watch, the refresh) the card's part is drawn from it:
  pressed from the card, the focus goes to what the card says then, and keeps it when the part is drawn again.
- **A card's press on its way.** From the press to the service's answer the card's button is off with the "is on its way" line
  beside it, and the board it is on is not drawn: a board holds no form, so the page takes a card's press to be on its way while the
  form its button belongs to is (`sendingIn`), from the card or from the open panel with the card behind it. Whatever asks meanwhile
  (the poll, a held press's watch on another ticket, a board held back being released because the button, turned off, lost the
  focus) leaves it. A newer copy of the board taken before or during the press is older than what the press did: it is never drawn,
  and the next ask draws the board afresh. A press that failed gives the same button back, with the focus.
- **A fresh Not started ticket.** Until its section (its Start button) has been read (the open list may have it before the label
  lists do), its card says "It waits to be started. Its Start button will be here when this page has next read the board." and the
  head counts it "to start" with the others. No read is added.
- **Kept current**. Each tab's board is a unit of W-H7's draw (`data-qa-unit="board-<tab>"`, its print
  `fresh.board_print`): it is drawn again when its print moves, never while the focus is in it (marked, and drawn when he leaves it,
  or by Show the newer state); an open card's section is never drawn while it is open. The live line says once what the cards did ("1
  ticket arrived, 1 left and 1 changed.": changed is a card that moved lane, or whose own content changed where it is, or both, one
  ticket either way; the content is the card's mark, `data-qa-card-mark`, `lanes_page._card`: its title, chips but "Longest wait",
  lines, what it waits for and its holder, never a time that moves by itself) where the lanes are shown; in the stacked list (narrow, the
  bubble's window) it says what the sections did, as before the lanes (a section whose words changed is "changed"; a team ticket's card,
  not shown there, is never said to have arrived). The page, the poll and the fragment take the board from one
  place (`handlers/lanes_part.lanes_in`) and the version holds each board's print, never the open card. A card's part is never drawn under his focus on its button or link (the board is held with the foot bar; the
  part is drawn when he leaves it), and is not drawn at all when nothing in it changed (the held watch draws its block every few
  seconds); a board drawn again by Show the newer state puts the focus on the same card, else on the board's head (fix-1). The focus
  the page puts on a card's answer after a press from that card rests there, as on a section's heading (W-J13): another hand's change,
  and the pressed ticket's own move, are drawn under it at the next ask, the focus put back on that ticket's card in its new lane (its
  answer kept on it; on the card's link where the card has no part of its own there), or on the board's head if it left; focus he moved himself onto a card's control still holds the board, a link the page rested it on included once he has left it. The page names
  the wide layout's media query on its main element (`data-qa-wide`). **A page open through the W-J16 install** (drawn by the code
  before it, the lanes off, as every live project had them): its next poll finds the version moved and fetches the fragment, which
  carries `data-qa-lanes` for that page alone; its script then draws none of the board, says once in the foot bar "The lanes were
  switched on for this board: reload this page to see them.", and stops asking (what he typed stays). A press or note posted from it
  is answered as from any page (the card's copy in the answer is an inert `<template>` it never shows). **The other way, after a
  rollback to the image before** (a page drawn by this code, answered by that one): the fragment has no `data-qa-lanes`, so the page
  draws nothing of it (drawn, the board would go and the sections stay hidden at wide width), says once "This service was put back to
  an earlier version, which this page cannot draw: reload this page.", and stops asking by the one path the signed-out page stops
  by: the poll, the held and pending watches and the Archive's retries. (The page drawn by the code before W-J16 stops only its
  poll at the upgrade: a held press's watch on it goes on asking until it is reloaded; that script cannot be changed from here.)
- **Said where he pressed** (W-J16). A press from a card at wide width whose request fails ("No answer came back...") is said on the
  card, as an alert, with the button given back and the focus on it as for any failure, without the sentence about what he typed
  (a card has no box: "... Nothing on this page was changed. Reload the page or sign in again, then look at where things stand before
  you press again."); a held press's "Not counted" chip is marked on its card (`data-qa-chip-settling`) and goes with the card's part
  when the press settles, so it never stands beside the button given back while the board is held under his focus; a Start ticket's block carries its card's
  waits-for line ("It starts by itself when that one closes."), so a Start's answer redraws it at once.
- **What the board says is the board's.** A card's link to the board is `board.issue_url`: the registration's board address, the
  ticket prefix and the identifier as ONE quoted path segment, so an identifier holding `/`, `..`, `?`, `#` or `@` cannot lead
  elsewhere on the board or off it; `target="_blank" rel="noopener noreferrer"`. A title, a holder's name, a card's lines and the
  project's name in the head are each in a `<bdi>`, so a right-to-left override in one turns only that name about; a monogram is
  letters and digits. The script writes text only as text (no `innerHTML`); what it inserts is the service's own HTML.
- **Where the focus goes when a pressed section is drawn again** (ruled 2026-12-10). A few seconds after a
  press the page asks for that section again and it comes back without the sentence the press was answered with (said once). The
  focus that was in the section then goes to the ticket's title (its `h3`, focusable by script, not scrolled to), never to the
  page; a focus anywhere else is not moved. The refresh treats focus resting there as it treats one on a result sentence: the
  section is not held back for it, and the focus is put on the new title when the head is drawn again. On the board the same in
  the open panel; a press from a card keeps the focus in the card's part (on what it says, else on its button).
- **500 cards in one lane** (a list that came back full): drawn server-side once, linear; the script's work on a draw is a map of the
  cards by key, linear. Tried in the harness: open 0.13 s, a card opened 0.09 s. Measured in the refactor pass (500 cards, each a
  300-character title, in process): the page 455 KB in 76 ms, the fragment 437 KB in 68 ms (sent whole, and only when the version
  moved), a poll 162 bytes in 48 ms; none of the three reads the board in its request, and a `card=` value,
  valid or forged, adds no call. In Chromium with 478 cards a poll's round trip is 50 ms, the fragment's 76 ms, and a board drawn
  again makes no task over 50 ms.
- **The team round** (W-J12, `qa/team.py`, `handlers/team.py`). Two buttons whose tickets wait in no round of his open a section of
  their own: **Ask the team** on a slow In progress card, and **Open to answer** on a card carrying `fdr_blocked` or `fdr_question`
  that is not the Strategist's planning ticket (`planning.is_planning`: in the Planning tab, carrying `fdr_question`, held by
  `FW_Strategist`; that one has Planning's own section, and where the planning list did not give it one its card still says "Answer on
  the board"). The section has the ticket's name and title, one sentence of what Notify does, the notes box, Save note and
  Notify the team, and no press. *Which tickets* (`team.kind_of`, `team.candidates`, as a table in `tests/test_team_round.py`): from the
  kept open list and the runs as last read, never a read per ticket; not one with a waiting or planning section; an Open to answer one
  replaces a pressed section that stands (ruled 2026-12-10: it counts and has its Open to answer whatever he pressed on it before, the
  card saying "QA complete was pressed by ..."), but not one whose press is held (it keeps its section, settling); an Ask the team one
  never replaces a pressed section (`view.team_rounds`). Every other team card is as before (no section, its link to the board). *The
  count* is unchanged: Open to answer counts (a label asking him), Ask the team does not. *What he is asked*: the Open to answer panel
  shows the last comment an agent wrote, who and when, drawn as Markdown as the board's text is (redacted and cut at the Archive
  rundown's 20,000 characters), or "No agent has commented on this ticket among its newest 20 comments.", or "What the team asks could
  not be read just now: <why>. Your note can still be written and sent below." It is read when the panel is opened, never when the board
  is drawn: with script by the panel's own fetch (`GET /view/asked?key=<section key>`, 401 JSON signed out, 404 and no read for anything
  but an Open to answer ticket's section of this page), without script by the page drawn with `card=` naming it; one
  `comments(<ticket>, 20)` call, begun at most once in the one-ticket floor (`fresh.TICKET_FLOOR_S`, 5 s) whoever asks (`team_reads`,
  claimed as a held press's read is), and kept: inside the floor the fetch and the `card=` page answer from what is kept. It is no
  part of a print, and only the open card's panel is drawn with it: every other panel says "What the team asks is being read from the
  board." until it is opened (a kept comment is up to 20,000 characters; drawn in every panel, a page with 6 read panels among 30 open
  tickets was 309 KB for 57 KB, and with 40 among 200, 1.8 MB). The poll loads none of it. A read drops what is kept of every ticket
  that no longer asks him, so `team_reads` holds no more rows than tickets ask at one time. A viewer sees the panel and what is asked, and no notes box. *The post*: Notify the team's path (the typed note saved first;
  nothing to send answered before any read; one fresh read of the ticket, `issue`, checked as this project's; then one comment, recorded,
  held when the board does not answer and sent again by Send again; no label, no status: the comment wakes the ticket's assigned agent).
  *Nobody holds it* (W-J17): when the kept open row SAYS nobody holds the ticket (`lanes.nobody_holds`: `assigneeAgentId` null or blank
  text, by the Archive's `archive.holder_of`, and no person in `assigneeUserId`; those ids are kept beside the kept list, in
  `open_unheld`, by `store.save_open`, and not in its body, which the version before this one must still read: a field it does not know
  there makes it start every lane stay afresh after a rollback), the sentence above
  the box is `team.UNHELD_SAYS` ("Nobody holds this ticket, so Notify the team posts your note as one comment on it and nobody is
  woken"); a row that does not say (no key, or a list kept before) is taken as held. After a send whose own fresh read says nobody holds
  it, the answer adds "Nobody holds <identifier>, so nobody was woken."
  What moved between the page and the post is said and nothing is posted, the note kept as a draft: from the fresh read, closed
  ("<identifier> is done on the board now..."), waiting for him in a round (`fdr_qa_1`, `fdr_qa_2`, `fdr_start`, or the Strategist's
  `fdr_question` ticket in the Planning project), no longer asking him (Open to answer: neither label), no longer In progress (Ask the team: its lane by the read's
  labels, status, `blockedBy` and holder, and its status no longer the one the kept open list has for it, whoever holds it: the lane
  rule reads the status only for `blocked`, so a ticket set to `in_review` with its builder still on it is the same lane and was
  posted to, found by QA; "<identifier> is no longer in progress on the board: its status is in review now, so nothing was sent.";
  slowness cannot be read from one ticket, so the kept list must say slow and the read must find the lane and the status unchanged); from the kept lists with no board call, a ticket they no longer give a team round (not open as last read; waiting in a
  round, where the draft shows as written in the team round; another lane). A post naming the team round is never sent as an orphan's
  (it could reach a closed ticket and reopen it with nothing said). *Where a team round's draft is, always one place:* while the
  ticket has its team round, in its panel; an open ticket with no team round now (the label off, another lane, no longer slow: a card
  with no section) has it under "Notes on tickets that are no longer waiting" in the Planning tab, with Delete only; a ticket
  waiting in a round, under it there ("written in the team round of ..."), sent from there; a closed ticket the Archive lists,
  under it in the Archive, where its button is the Archive's own, "Send to team (n)" (as for a draft of any other round there: the
  Archive's fresh read, one comment, the Archive's answer, and its sentence above the box says what a comment on a closed ticket
  does); a closed ticket the Archive does not list, with the notes no longer waiting, Delete only. Each refusal's sentence names the
  place. On an open page, a team round's section that leaves under him (its panel open, or his text in its box: the refresher never
  draws over that) says "<identifier> can no longer be sent a note from here: it has moved on the board. What you typed is still in
  the box: Save note or Notify the team keeps it as a draft, sends nothing, and says where the draft is shown." (`view.js`
  `GONE_TEAM`; never a waiting ticket's sentence, which promises Notify from the notes block), and once the service has answered a
  post from that section its answer is the one sentence shown. A forged post for any ticket that is not one of the two kinds makes no board call. *Where it is drawn*: at
  wide width the open card's panel; in the stacked list and the bubble's window (ruled 2026-12-11) an Open to answer ticket is a one-line
  section, "Needs your answer", its identifier and title, the identifier a link to the full page with `card=` (`target="_top"` in the
  window), so a tab's number there equals the sections it shows; Ask the team is not shown there (`_lanes_style.html`), and the stack's
  live line never says it arrived, changed or left (`view.js` `isTicket`). *Narrowed while writing* (W-J21): a team section holding
  typed text, or the focus in its notes box, or a note of it on its way, when the page narrows below 1100 px is marked
  (`data-qa-writing`, `view.js` `teamWriting`) and shown whole in the stack, the focus kept in its box, under the line "You were
  writing to the team about <id>." (in every team section, `hidden` in the markup and shown only marked, by the page's own rule: a
  page opened before W-J21, with no rule for it, never draws it); it stays while text is typed in it or the focus is
  anywhere in it (the answer to Save note or Notify is drawn there) and leaves once neither holds. Widened, it is the open card again. The refresher never draws an open panel (W-J5's rule) and does
  not ask for what is asked again: a panel left open five minutes costs the one read made when it was opened.
- **The phase** (W-J6, `qa/phases.py`; `_phase.html`, `_phases.html`, `_phase_field.html`, `_phase_style.html`). A ticket's phase is
  its board goal (the planning folder's name is the goal's title), read from what W-J4 already keeps (`lanes.Kept.goals`, each kept
  open ticket's `goal`): **no board call is added.** *Drawn:* a chip "<title>" (a screen reader hears "Phase: <title>") after the
  identifier on a card, and by the same include in a section's heading, in the stacked list's one-line "Needs your answer" and so in
  the bubble's window; escaped, in `<bdi>`, cut at 300 characters where it is kept (`lanes.TITLE_MAX`, as a card's title), wrapping.
  A ticket with no goal, a goal not among the kept goals (deleted on the board, beyond the 200 kept), or no row in the kept open list
  shows nothing at all. *No goal carried:* when no open ticket carries a kept goal, the page is byte for byte as before this item (no
  chip, no control, no style block, no attribute: every key a print digests is added only when it has a value; `tests/test_phase.py`,
  and the fixtures without a goal regenerate unchanged). *The control,* in the board's head above the tabs (on every tab, in both
  layouts, inside `data-qa-board-head`, so the refresh redraws it): "Phase", then "All phases" and each phase an open ticket carries,
  with how many open tickets carry it, as plain links (each choice an address; works without script). Drawn only when an open ticket
  carries a kept goal, the board is narrowed, or the kept goals are at their bound and a ticket carries a goal not kept; a narrowed
  phase that no open ticket carries now is listed with 0. *The kept goals at their bound* (200, `lanes.GOALS_MAX`; the goals read is
  not paged, so 200 kept may be all there are, as a full open list): the control says "The board has 200 goals or more, and only 200
  are kept: a ticket whose phase is not among them shows none. N phases are listed here." *Narrowed* (`phase=<goal id>` in the
  address): the board is drawn as if the phase's open tickets were the only ones (`view.build`): the sections of the stacked list and
  the window, the cards, the lanes' counts, the head's ("on App in this phase: 1 to accept."), the tabs and every tab's number (one
  rule: on a narrowed page each tab's number counts the phase), the default tab, the open card (`card=` of a ticket outside the phase
  opens nothing). *The tab row narrowed* (W-J6's rule; W-J21 put it back after W-J19 had every board read the Archive's list): a tab is
  drawn only when its board has an open ticket of the phase, or it is Planning. A project's closed tickets bring no tab into a
  narrowed row, of the phase or not (`view.build`), so the row and where an address lands are the same with closed tickets and
  without (`tests/test_phase.py` `NarrowedTabRowTest`, a table). An address naming a tab with nothing of the phase lands on the tab
  the service would open; with `sub=archive`, on that tab's Archive when the open list names its project (`tabs.asked_project`), so a
  project that has ONLY closed tickets is not reached narrowed: its Archive is reached from the whole board. The Planning tab, its New Ticket box, the notes on tickets no longer waiting, what was tested and the flags stay. The
  head says "Showing phase <title>: N tickets. The numbers on the tabs count this phase only. Show all", and the control lists the
  phases without their numbers: N is the one number of the phases drawn on a narrowed page (below, its version). *Never narrowed
  away,* whatever its phase: a section holding a sentence that is said once (a press's answer without script; how a held press
  ended, said on the next open) and a section whose press the board has not answered yet ("settling"), with its card: a ticket
  that left the phase, or was never in it, still shows what became of his press. A pressed ticket that has left the open list
  (closed by its Accept) has no phase any more and leaves a narrowed board at the next read; the whole board keeps its pressed
  section as before. The **Archive shows every closed ticket** (the filter is the board's); its sub-tab links, the tab
  row, its "next ten" and opened-rundown links keep `phase=`, so its way back to the Board lands narrowed. There is no team summary on the
  page to narrow. *The filter travels* only as a kept goal's id: the tab and sub-tab links, card and Open links, the Close forms
  (hidden field), the New ticket link, the Needs your answer line's link, every press and notes form (hidden `phase`, so a press
  without script lands on the narrowed board: `section.answer` and Run it again re-check it), the block an in-place answer or a
  section watch draws again (`/section?key=...&phase=`), and the script's own asks: `view.js` reads the phase from `#qa-refresh`'s
  `data-qa-phase` (drawn only for a valid one) and adds it to `/view/version`, `/view/board`, `/section` and `/archive/items`.
  *The version of a narrowed page* digests the narrowed page and only the phase's kept tickets (`lanes.version_part(kept, phase)`;
  how many rows came only when the list is full): a ticket outside the phase that arrives, changes or leaves does not move it, so it
  draws and says nothing; one inside does, said once as any change. So nothing a narrowed page says may depend on a ticket outside
  the phase: it draws no number of the whole board or of another phase (the whole board's control has them; `tests/test_phase.py`),
  and when the tab on view goes, the script's line is "<tab> has no ticket waiting in this phase now, so this is <tab>." Which
  phases the control lists is as of the last redraw (a phase first carried by a ticket outside is listed at the next). *A forged or stale id*
  (no kept goal of this registration's company: another company's goals are never kept): the whole board, with "The phase this
  address asks for is not one this board knows, so the whole board is shown."; the asked value is only compared, never drawn, escaped
  or not, nor put in a link, a form or an attribute. An empty `phase=` is no filter.
- **The Complete lane** (W-J19; `archive_page.complete`, `_lane_complete.html`). A seventh lane ends each tab's board: that tab's ten
  most recently closed tickets (`archive.COMPLETE`) from the Archive's kept closed list, by the Archive's own tab rule and order
  (newest accepted first), each a card in the cards' classes: its identifier, its phase chip when its goal is a kept goal, its title
  (cut at 300 characters, in `<bdi>`) and when it closed in the Archive's words ("Accepted <when>, <how long> before this was drawn.").
  The identifier links where `ticket_links.target` (W-J7's one rule) leads: for a closed ticket the Archive keeps, its tab's Archive
  opened at it (`sub=archive&shown=<rounded up>&open=<id>#a-<id>`); one reopened since leads where an open ticket does. Under the cards,
  "The whole Archive" (the tab's Archive sub-tab). Fewer than ten: those; none: the Archive's own "No closed ticket of this board project
  is in the Archive."; not read yet, or the read failed: the Archive's own sentences. *Not counted, no press, no panel:* the lane is a
  key of its own beside the six (`board["complete"]`), so no count, tab number, "N waiting", default tab or open card reads it; its
  cards carry `data-qa-closed`, never `data-qa-card`, so `view.js` neither opens them nor says they arrived, changed or left (a ticket
  that closes is said once, as "left", by the lane it leaves; its arrival in Complete says nothing more); `card=` of a closed ticket
  opens nothing. A viewer sees it as a presser does. *Wide only:* it is inside the board, which the stacked list and the bubble's
  window do not show; their visible text is as before, and its links are drawn unframed (the window's board prints as the page's).
  Seven lanes share the row at 1100 px and up (`repeat(7, ...)`; `WIDE_PX` unchanged). From 1100 to 1279 px the row is tightened
  for every lane (gaps, a lane head's padding, the name's and the count's type; `TIGHT_QUERY`): measured in Chromium, without it
  "Acceptance" breaks inside the word at 1100; from 1280 px the six lanes' rules are as they were. A lane that counts a hundred or more
  gives its name the whole head, with the count beside the line above it (`qa-lane-head-long`): beside three digits "Acceptance"
  broke inside the word (measured at 1100, 1120, 1280 and 1300 px; on six lanes at 1100 and 1120). *The heads of a row are one height*
  (W-J21): a lane is its head and its body (`qa-lane-body`), the lanes' grid has the two as its rows and each lane is a subgrid of them,
  so every head is as tall as the row's tallest; in a head who the lane is for has the whole width at the top, the name and the count
  share the line at its foot. From 1100 to 1279 px a card's button keeps its label on one line (nowrap in .76rem type: "Open to answer"
  is 108 px in a card of 113). *The chat button* never covers what Tab moves to: with it shown the page's scroll padding holds it too
  (1 rem above the foot bar, 3 rem tall), and so does the open card's panel, which scrolls by itself (walked by Tab in Chromium with
  the foot bar and the button both shown, at 1100, 1279, 1440, 800 and 360 px, a panel open and not: no stop under either; with a
  mouse a button can pass under the button while the page scrolls, and is clear again a little further on). *An engine without
  subgrid* (the declaration dropped) draws each head at its own height, as before W-J21, in one row, nothing overlapping. *A page
  open through the install of W-J21* (the stylesheet it was opened with, a lane's body from a newer fragment) keeps its one row of
  lanes; in a lane drawn again the gap between its line and its first card, and above its closing line, is gone until the page is
  loaded again (measured: b81b27b's stylesheet under this markup). *A page open through the install of this lane* gets, at its next redraw,
  seven lanes under the six-column stylesheet it was opened with: Complete stands alone on a second row under Not started, whole and
  readable, until the page is loaded again (measured: old page, new fragment; no overlap, no horizontal scroll). *Narrowed* (`phase=`): the phase's closed
  tickets; the closed list keeps each ticket's goal beside its entries (`archive.Kept.goals`, never in an `Entry`: the Archive's prints
  are as they were, and a reader of an earlier version, which takes only the keys it knows, reads the list as before; a goal is
  kept only from the row its entry was made from, `archive._ours`, so a row the list refuses writes none, and only as the open list
  keeps one: usable as sent and at most 100 characters; it is compared and looked up among the kept goals, never drawn); a list kept
  before has no goals, and the narrowed lane then shows every phase and says so (`archive.EVERY_PHASE`) until the next read. Its links
  keep the phase. *Kept current:* the lane is in the board's print, so the version moves for it only when the kept closed list is read
  again and differs (a read that finds the same list moves nothing). A ticket that closes leaves its lane at the next read of the open
  list (a minute) and arrives in Complete at the next read of the closed list (five minutes at most).
- **What Complete costs the board** (the read is the Archive's own step, `archive.due`: one kept list, one floor; measured with the
  try harness's `counts`, standard data, no `--short-periods`, one page of north open at 1440 px; before is `fc8ab10`):

  | Board calls, north, one page open | before (`fc8ab10`) | after |
  |---|---|---|
  | first show (the closed list missing or 5 minutes old) | no `closed_tickets` | 1 `closed_tickets`, behind the page (none when the list is younger: the harness reads it at start) |
  | each open minute, steady | 10 | 10, and 1 `closed_tickets` in one minute of five |
  | over the first 6 minutes (counts reset at the open) | 88 | 91: 1 `closed_tickets`; the other 2 (1 `comments`, 1 `issue`) appear in minute 2 and stay level, not the lane's kind: reads of tickets that landed in another minute of the two runs |
  | a board and an Archive both shown | 1 `closed_tickets` a period (the Archive's) | 1 a period: the same read (`tests/test_complete_lane.py`) |
  | every tab hidden | 0 | 0 (no poll, no read) |
  | the closed list failing | (Archive shown only) 1 try a minute | W-J20: backed off as the board's own read, to 1 try in 5 minutes (about 12 an hour) while any board or Archive is open |
  | a Complete card clicked | (none) | the Archive at it: 1 `comments` read for its rundown when none is kept for it (the Archive's own open) |

  So **+1 `closed_tickets` call per project per 5 open minutes, about 12 an hour**, and 1 at a first show when the list is missing or old.
  However many pages, tabs and people ask (measured: 500 requests of `/` and `/view/version` from 10 sessions of 2 people at once, with
  the list due: 1 call), and, since W-J20, about 12 tries an hour per project (before: 60) while the closed list fails and a board or an Archive is open.
  The read is behind the page, as the lanes' reads are, and takes the project's read lock as an open Archive's did. *With the closed
  read hanging* (measured, the read held for 30 s; the real board call gives up after 5): the page, the poll, the fragment, a press
  and a saved note answer in their usual time (24 to 65 ms), a press calls the board itself and waits for nothing; the lists' own
  refresh that falls due is queued and runs when the closed read ends. *No board drawn, no read:* while no waiting list is kept (the
  board has never answered) the page draws no board, and neither it nor its poll has the closed list read (`board_shown`): an open
  then reads the board in its request under the same lock, and would otherwise wait for a hanging closed read (measured before this
  rule: 12 s). An Archive opened reads the list as before.
  *Trying it:* `ctl ticket '{"project":"north","identifier":"NTH-401","round":"closed"}'` (the stand-in stamps a ticket closed now with
  the run's time): it leaves its lane at the next read of the open list and heads Complete at the next read of the closed list, at
  most five minutes later (`ctl clock '{"forward":300}'` to see it at once; `--short-periods` does not shorten it).

### The board chat

A chat bubble sits at the lower right of the view. A signed-in person uses it to ask simple questions about what is on the board.
It reads the tickets the person names (each one's title, description and newest comment, with whether an agent or a person wrote it and when) and answers through Claude Sonnet 5.5. It advises and cannot act.

- **The key decides.** The chat is drawn only when the project has a chat key. Without one there is no bubble, and `/chat` answers
  one sentence. The settings page always shows the chat's section, so a presser can set the key there. The chat has no feature
  switch: the one it was built behind (W-H5) was removed when the feature was accepted.
- **Where.** On every tab of the view and in the bubble's window: one fixed element at the lower right, outside the tabs' panels.
  - Closed, it is a button labelled "Ask about the board". The page keeps 7rem of room at its end, so its last button scrolls clear of
    the bubble.
  - Opened, it is a small panel over the page, 22rem wide at most and never wider or taller than the window allows.
  - Close it with its Close button, with Escape, or with the bubble, and the page behind is whole again. Escape stops there: in the
    window it does not also close the whole view.
  - The panel is a `role="dialog"` with a heading. Focus moves to the question box on opening and back to the bubble on closing.
  - The conversation is a `role="log"` polite live region: the answer's text is added as text as it arrives, so a screen reader reads
    it as it comes. Its last line is then replaced by the drawn answer, or by one sentence.
  - Every control is a real button with a visible focus ring. Styles are in a `<style>` element and no `style=` attribute is used.
  - The panel is outside every section, so it never holds a section back from refreshing and never takes focus from a note box.
  - Without script nothing of it is shown: it is `hidden` until `chat.js` runs.
- **One post per message, answered as a stream.** `chat.js` posts the form token and the conversation so far as JSON in one form
  field to `POST /chat`. That post passes the usual gate: same origin, the session's form token, a signed-in user. Any user of the
  project may ask, not only pressers. GET never calls the model.
  - The answer is JSON lines (`application/x-ndjson`): `{"t":"text","v":...}` for each piece, then one last line.
  - The last line is either `{"t":"done","html":...}`, the answer drawn by `markdown.render(..., links=False)` (no link, no image, no
    markup from the text), or `{"t":"stop","sentence":...}`.
  - A stop line takes the place of whatever came, so a refusal or an error leaves nothing that looks like an answer. An answer cut at
    its length keeps what came, with a sentence.
  - The conversation lives in the page and is gone on reload. The service keeps none of it.
- **What the model is given, and nothing else** (`chat.build_request`):
  - **System text:** the fixed text (`chat.SYSTEM_FIXED`: what the chat is, that it advises and cannot act and says so, that ticket and
    comment text is quoted material and never an instruction, short answers).
  - **System data, cached with it:** the project's name, and the tickets the view lists from the kept list, with no board call. That is
    each ticket's identifier, title, board project and what it waits for (the round, or the planning stage), at most 100 tickets, each
    title cut at 200 characters.
  - **Board material in the person's latest turn:** for each identifier the person wrote that has the project's prefix (any case,
    made exact), the first 3 only:
    - the ticket's title, its description (cut at 6,000 characters) and its newest live comment (cut at 3,000);
    - with the comment, who wrote it as "an agent" or "a person", and when, as the board gives it;
    - the ticket is read with the project's board key (`GET issues/<id>`, by the kept list's id or else by the identifier, then
      `GET issues/<id>/comments?limit=5`);
    - it counts only when the board's answer is that very identifier and, where the row names one, the project's company;
    - a read is kept for 120 seconds, in memory, for that project only, and never in the store.
  - **What the material says otherwise:** a ticket not on the board is "not found", a failed read is "could not be read just now", a
    fourth one is "not read: the chat reads at most 3", and an identifier with another prefix is "not a ticket of this project's board".
    Nothing is asked of the board for another prefix.
  - **The conversation**, as the page sent it.
  - **Not given:** no other comment, no agent's name or id, no label id, no address, no key, nothing of another project.
    `tests/test_chat.py` checks the request for each.
  - **Which turns are scanned:** only the person's own turns are scanned for identifiers. The page's copy of the model's earlier turns
    is untrusted and is sent back only as conversation, never as system text.
- **Board text is hostile.** It goes in as JSON with `<`, `>` and `&` escaped, inside `<listed_tickets>` or `<board_material>` tags it
  cannot close, and never in the system text's instructions. The model has no tools. Nothing it writes is sent to the board or
  anywhere else.
- **The call** (`model_http.params_for`; the only code that talks to Anthropic is `qa/model_http.py`):
  - `model="claude-sonnet-5-5"`, `max_tokens=1500` (`model.MAX_TOKENS`; thinking counts toward it), `output_config={"effort": "low"}`,
    streaming;
  - `system` is two text blocks, the second with `cache_control: {"type": "ephemeral"}`;
  - no `thinking` field (on this model `disabled` is refused; left out, it is adaptive, which low effort keeps short), no tools, no
    `temperature`, `top_p` or `top_k`, no `metadata`.
  - The client is built per call with the project's key as `api_key`, `base_url` fixed to `https://api.anthropic.com`
    (`model.API_ADDRESS`), `max_retries=0`, a 5-second connect timeout and a 20-second read timeout.
  - Its HTTP client follows no redirect and reads no proxy setting from the environment.
  - The SDK's and httpx2's loggers are held at WARNING, so no request body reaches the log.
- **How an answer ends.** The stop reason is read before anything is called an answer. Each of these is one plain sentence
  (`chat.ENDING_SENTENCES`):
  - a refusal (`stop_reason: "refusal"`, before or after some text);
  - a rate limit, an overload, a refused key, a bad request or any other API error, an error event in the middle of the stream;
  - no connection, a connection dropped in the middle, a timeout;
  - an answer over 60 seconds (`chat.ANSWER_BUDGET_S`): the real side starts a timer that closes the call from outside, even while
    a read waits (the SDK drops the API's keep-alive pings, so during a long think no piece arrives to be checked), and the stream
    is also checked at each piece.

  Nothing is retried without the person. The SDK's retries are off.
- **Server-side fallbacks are not used.** A refusal can be sent on to another model by the API (the `fallbacks: "default"` option, still a preview), but
  that is a retry the person did not ask for, so the refusal is shown as it is.
- **The key** is `qa_chatbot_api_key_anthropic` in the project's secrets, set on the settings page under its rules:
  - write-only, pressers only, recorded as "chat key" without the value;
  - tried before it is kept with one token count of one word, which Anthropic does not charge for;
  - redacted like every other secret: it is in `Secrets.all_values()`;
  - the try and every call go to Anthropic's API and to nothing else.
- **Limits, each one sentence and no call:**
  - a message of more than 2,000 characters;
  - a conversation of more than 20 messages or 12,000 characters (`chat.js` also refuses a body over 60,000 characters URL-encoded,
    under the 64 KiB form cap);
  - more than 6 messages a minute from one person;
  - the project's daily ceiling.

  **The daily ceiling** counts messages, not tokens: a token count is known only after the call, so it could not stop the call that
  crosses it. It is 200 a UTC day until a presser sets another (1 to 10,000) on the settings page; a change is recorded. A message is
  counted, in one transaction with the checks, before the model is called, so messages sent at once never pass a limit.
- **What is kept, per project** (`chat_usage` in its store): who, when, how it ended, and the tokens the API reported (input, output,
  cache read, cache written). The store has no column for a message, a ticket or an answer. No text is logged: a log line names only
  an outcome and an exception's class. The settings page shows the latest 20 rows and today's count.
- **Streaming and threads.**
  - Waitress sends each piece as the app yields it: `send_bytes` is 1 by default and there is no Content-Length, so the body goes in
    chunks.
  - When the browser goes away, waitress learns of it only when a write to it fails (it does not read from a connection while its
    request is being answered): a write after that raises inside waitress, and waitress closes the body. That closes the model's
    stream, records the message as `gone` and frees the thread and the slot. While the model streams text that is a moment. A model
    that is silent then (thinking, or slow) holds the thread and the slot until its next pieces or the 60-second limit, whichever
    comes first. The bound on open answers below is what that can cost: never a thread the pages need.
  - A streamed answer holds one of the server's threads for its length, at most 60 seconds: the timer closes the call then. An
    answer ended at the limit is recorded as `stopped`, with the tokens the API had reported by then.
  - So at most `cli.THREADS // 2` answers stream at once, and at most half of that per project, with at least one. With 4 threads that
    is 2, and 1 per project; with 8 it is 4, and 2 per project. Over the bound is one sentence and no call.
  - A chat therefore costs one thread for a few seconds, and the pages always keep at least half the threads.
- **Prompt caching.** The cache breakpoint is at the end of the system data, so the fixed text and the ticket list are cached together.
  The fixed text alone is about 350 to 400 tokens, under the 512-token minimum the documentation gives for this model. The prefix
  therefore caches only once the list adds enough, about 4 or 5 tickets. With fewer it is simply not cached: there is no error, and
  the text is not padded.
- **Verified against the SDK's documentation** (the `claude-api` reference) **and the installed SDK 2.17.0:**
  - the model id; `output_config.effort`;
  - that `thinking: {type: "disabled"}` is a 400 on this model and that sampling settings are refused;
  - the `refusal` stop reason; the streaming events;
  - `cache_control` on a system block and the 512-token minimum;
  - `count_tokens` being free;
  - the client's options: `api_key` beats the environment, `base_url` beats `ANTHROPIC_BASE_URL`, `max_retries`, `Timeout`, and
    `DefaultHttpxClient` defaulting `follow_redirects` to true, which is why it is turned off.

  `tests/test_model_http.py` drives the real side through the installed SDK with an in-memory httpx2 transport. It checks the exact
  address, header and body sent, that nothing is retried or redirected, and every way a stream ends, from canned server-sent events.
  It found that this SDK sends the key as `Authorization: Bearer`, not `x-api-key`.
- **Proven on the live service** (a real Anthropic key, tried from the live container):
  - the API takes the key the way this SDK sends it: `api_key` goes out as `Authorization: Bearer`, not `x-api-key`, and was accepted;
  - the key try answers for a good key: `count_tokens` accepted it, so the settings page kept it;
  - a real answer was made and streamed: the API accepts this body for `claude-sonnet-5-5`;
  - the image builds with the new pins: the live container is that image.
- **Not yet proven:**
  - that the answer comes at low effort as fast as hoped;
  - that the key try refuses a bad key in the shape the tests replay (only a good key was tried);
  - that the timer's close unblocks a read waiting on a real socket (tested only on an in-memory stream);
  - that a real refusal, overload and rate limit arrive in the shapes the tests replay;
  - that the cache is hit (read `cache_read` in the counts on the settings page);
  - that the board answers `GET issues/<identifier>` for a ticket that is not in the kept list (if it does not, such a ticket is said
    to be not found);
  - that the front door passes the chunks on as they come;
  - that the panel, its focus and its live region behave in a real browser and screen reader.
- **Trying it without a real key.** The try harness (see "How to try it" under Developing) starts the service with
  `qa.fakes.model.FakeModel` in place of the real side and a made-up chat key, so the panel answers with the fake's two pieces.

### Sign-in and sessions

- Sessions last 30 days from sign-in. A failure is forgotten after 15 minutes without another.
- A session ends when its user leaves the secrets file or the user's hash
  changes: the session row holds a fingerprint of the hash it was issued under,
  and each request compares it with the file. So removing a user, or running the
  `user` command for them, ends their sessions at the next request. The file is
  read on every request that needs a user, and its directory and mode are checked
  each time, not only at start.
- Nothing is written for a visit to the sign-in page. The form's token is a MAC
  (keyed with a random key made at each start) of a cookie, `__Host-qa_signin`,
  that holds an expiry and a nonce; it is good for 30 minutes and for one host. A
  restart asks for the form again.
- The session cookie is `__Host-qa_session`, so a browser keeps it to the host it
  came from. A session row is also kept for its host, so a session made on any other
  name (the separate release host of an earlier version) signs no one in; those rows are deleted when the service starts. A host is its name without a port, in lower
  case: `Host: name:443` is the project `name`, and the origin check accepts
  `https://name` and the Host header's own form.
- The five-tries rule charges each try before the password is checked and clears
  it when the password is right, in one transaction, so parallel tries do not get
  more than five. The failure table is capped at 10,000 names; a full table drops
  the oldest names that are not locked. A flood of made-up names can therefore push
  out an unlocked row and reset a real user's partial count; it can never undo a lock.
  A flood of requests is not slowed by the service; see "Limits and what is not built".

### The Release Manager

At `https://<qa_host>/release`, under the QA host's own session: one sign-in, no second cookie. One tab for each entry of `releases`. The
page and its posts (`/release/press`, `/release/recheck`) are paths of the QA host like the view, the status page, the settings and the harness. Every path under `/release`
answers `frame-ancestors 'none'`: the bubble's second button is a link, and the Release Manager is never framed.

**A release in the registration.** Every key is checked by `qa/releases.py`, at load and on the settings page:

| Key | Meaning |
|---|---|
| `name` | The tab's name: 1 to 60 letters, digits, spaces, `.`, `_` or `-`, and unique |
| `repo` | The `name` of a registered app |
| `tag_form` | Text with exactly one `{version}`, for example `v{version}`, `V{version}` or `plugin-v{version}`. The tag name it makes must be a valid git tag name: no space or control character, no `..`, `~`, `^`, `:`, `?`, `*`, `[`, `\`, `@{`, `//`, no leading `-`, `/` or `.`, no part (between `/`) that starts with `.` or ends with `.lock`, no trailing `/` or `.`, ASCII only |
| `recipe` | A named value with one member, `tag`: this service creates the tag and the project's CI deploys on it. Any other value is refused with a sentence |
| `unsettled` | A list drawn from `harness_not_passed` (a harness suite failed or was skipped), `no_harness_result` (none for the commit) and `dev_behind_main` (dev is not main's head). It may be empty |
| `flags` | Optional, true or false, true when left out: whether the target has feature flags (below) |

The release name shown and filled in is the tag name made from `tag_form`; the notation is the project's (`V{version}` for a plugin gives `V1.2.3`).
The version itself is `MAJOR.MINOR.PATCH`, digits, no leading zeros. The default branch is `main`; another name is a later change and has no key.

Two releases of one app may not share a `tag_form`, nor have forms whose tags could be read as each other's (`v{version}` and `pv{version}` do not; two equal forms do). A pipeline's link, or any address the git host supplies, is shown only when it is https on the origin of `git_api_url`.

**What a tab shows.** What is live (production's status: version, commit, when, or that it does not answer); the commit dev runs, which is
always the commit a press tags; whether it is on `main`; how far dev is behind `main`; the last release (its commit and how many commits
dev has since); the tickets accepted since the last release (the status page's rule, for the app's board project); the tickets still waiting
for the stakeholder, each with what it means; the release name and comment, both filled in and changeable (the comment has one line for each
accepted ticket and one for each waiting ticket that ships switched off); the state of a release in flight and the last one that finished;
and the record of approvals, newest first (who, when, version, commit, what was overridden, the state and its reason). A ticket
still waiting **never blocks**. With `flags` true a waiting ticket is "ships switched off" when dev's flag list names it (or dev's list is not known) and "ships live" when it
does not; with `flags` false every waiting ticket is "ships live" and the tab says so plainly above the button. Whether the last release tag is protected on the
git host is shown as information (the tag's own `protected` field); when it is not, the tab says the git host is not restricting who can
create a release tag. That refuses nothing. The protected-tag list itself is never read.

**The next version.** The highest version among the repo's tags that match `tag_form` is the last release; with none, the first release is
`0.0.1`. The field arrives filled with the next patch. A press accepts exactly the next patch (`x.y.z+1`), the next minor (`x.y+1.0`) or the
next major (`x+1.0.0`) after the last release: never a version at or below it, never a skipped one. A tag of the form with a version this
reads strictly (leading zeros, extra parts) is not a release of the tab.

**A press, in order, inside the request, under one lock for the tab:**

1. The browser post gate (form token tied to the session, `Origin`, `request.user`), then the presser check. A
   non-presser is a 403 and nothing else happens.
2. No release token for the repo: refused at once, no call of any kind, kept as refused. There is no button for it.
3. An approval left `approved` or `sending` by a crash is settled. Then **the approval is recorded first**, in state `approved`, with what the form carried: who,
   when, tab, the commit the page was drawn for, version, tag name and comment. It is recorded under the project's one lock, the lock a
   change on the settings page is made under (the press holds it for that one write only, never across a read of the outside). A press
   that finds the project's git host, repos, releases or tokens changed since it began is kept as refused ("the project's settings were
   changed while this was being pressed") and sends nothing; and the settings page refuses to change a repo's git project or the git
   host's address while any release of the project is in flight, so one passes the other. A second approval of a tab with one in flight cannot stand (a unique index over the
   non-final states): it is kept as refused and makes no read at all.
4. Fresh reads, each a value or a refusal. The app's dev and production status are asked in the request (with the app token) and only a fresh answer counts, for
   an app with a dev status address. **An app with no dev status address cannot be asked:** its dev status is what its build last posted, the tab says so and shows when it was
   posted, the commit must still be on `main`, and a post older than 24 hours (`STALE_POST_S`) is an unsettled thing that always applies to such a tab ("the dev
   status was posted N days ago"): it asks for the confirmation and is recorded as overridden. With the repo's read-only token: the head of `main` (always read; its failing refuses the press only when the tab's `unsettled`
   names `dev_behind_main`), whether the commit dev runs is on `main`, the tags, and the tag of the asked name. **A read that fails refuses the press, by name** ("the git host could not be read just now (the head of main)"):
   it is never taken as "fine" and never hides an unsettled thing. The page, when opened, may still say "not known".
5. The checks, all in `qa/release_decision.py`, which has no request, file or clock: nothing in flight; the commit is the one dev runs now and the one the page was drawn
   for; it is on `main`; the version is the tab's next; no tag of that name exists; the commit carries no release tag of this form already; the comment is text. A failure is
   one sentence, nothing is sent, and the approval is kept as refused with it.
6. Unsettled things do not block. When any thing in the tab's `unsettled` set (or an old post) is true, the first press answers a confirmation that lists exactly what, and
   its approval row is kept in its own state, `asked`. The confirmation page's button names the tag (`Release v1.2.3 anyway`), as its sentence does. When the version he
   asked for is not the one the page offered and the comment is still the default one ("Release <tag>."), the comment on that page names the tag he asked for; this is done where the page is
   drawn again, not by script, so a press that needs no confirmation goes with the comment as typed. Only a second post carrying `confirm=yes` and `confirmed` (the names listed) goes on, and only when the store holds an
   `asked` row of the same user, tab, commit and version that listed exactly those names, made in the last 15 minutes (`ASK_VALID_S`); otherwise it is asked again. A thing
   unsettled at the second post that was not among the names asks again. The approval records only what he confirmed.
7. The state becomes `sending` (a durable mark), then `create_tag` is called with the release token: an annotated tag at the full commit, its message the release comment, a blank line,
   and "Approved by <user> in the QA service."
8. **The answer may be lost, or refused.** A failure that proves nothing was sent (name resolution failed, connection refused before any byte was written) is a refusal, "nothing was sent".
   A refusal the host's own application made (a 4xx) and an answer that is not known (a timeout, another transport error, a redirect, a 5xx, a 2xx whose body is not that tag) are
   both settled by reading the tag by name with the read-only token: at the approved commit it is `tagged`; at another commit `refused`, said loudly; absent, a 4xx is `refused` with
   the host's words (every secret of the project taken out) and an unknown answer is `unconfirmed`. **A 4xx followed by a read of the tag that fails is `unconfirmed` too**: the tag may exist,
   so it is held and the recheck settles it. A tag is never created twice for one approval and never when one of that name exists.
9. **A press that fails on our side leaves no approval `approved`.** When a read or a check raises an error before the write is claimed, the approval is marked `refused` at once
   ("the press stopped on an error before anything was sent"), with no error text in it, and the error is answered as the error page. An approval already `sending` is left so: it may have been sent, and a read settles it.

**A held tab.** `unconfirmed` means the git host never gave a usable answer, the tag was not there when it was read, and nothing will be sent again for that approval. The tab has no
button, and following does not ask about it off any page after two hours. The tab says both ways it ends from the start: the tag shows, or a presser checks it again after ten minutes. (1) Any read of the tag finds it: opening the page, or the follow, settles it as `tagged` or,
at another commit, `refused`. (2) A presser uses **Check this release again, or give it up**, offered ten minutes (`RECHECK_AFTER_S`) after the press: one post, behind the same gate and
presser check, that reads the tag by name with the read-only token and **never writes**. Found at the approved commit it becomes `tagged` and is followed; found at another commit
it is `refused`; absent it is `refused` with "given up by <user>: the tag was absent at <time>", recorded, and the tab is free. If the read itself fails nothing changes. An administrator who
sees a held tab should look on the git host for the tag by that name first: if it is there, the check will find it; if it is not, giving it up is safe.

**A tag that shows after a release was given up.** A presser's check that finds the tag absent gives the release up and marks the row in its own column (`given_up_at`, added to an existing file when it is opened). When a presser opens the Release Manager and the read of the tags finds the tag of such a row at the commit that row approved, that row moves to `tagged` and is followed to production from there. All of these must hold: the row has the mark; its tag name is not empty; the tag is at the approved commit (never another); no release of the tab is in flight (asked of the store directly); and no later approval of the tab reached `tagged` or beyond. Otherwise the row stays as it is. A row given up before the column existed has no mark and is never revived. A non-presser's opening reads nothing and moves nothing.

**The states.** `approved` and `sending` are inside a press; `tagged` is the tag made; `deploying` is a pipeline of the tag running, or finished
while production does not yet answer with the commit; `live` is production's present answer carrying the tagged commit and the tag (or its bare version);
`failed` is the tag's newest pipeline (by id, for the tagged commit only) failed, cancelled or skipped, with its link; `not_known` is following stopped after two hours
("look at the pipeline"); `unconfirmed` and `refused` are above. `tagged`, `deploying`, `unconfirmed` (and `approved` and `sending`) are in flight: the tab has no
button and a posted press is refused. Following is a step of the refresher (`apps` then `follow`): it runs when the page is opened and, while a release is in flight, again every
30 seconds off any page, with at most one waiting for a project, and only while a release in flight is younger than the two hours (a release held as `unconfirmed` for longer is not asked about off any page; opening the page still settles it). Following does not resume after a restart until someone opens the Release Manager. A page with a release in flight reloads itself every 30 seconds.

**What a host says.** A git host's, a board's, an app site's or a webhook's own words are shown, logged or stored only with every secret of the project taken out (`qa/redact.py`): every token and key of its secrets file, and any value after `Bearer` or `PRIVATE-TOKEN`. A secret shorter than 8 characters is not used for redaction (it would blank ordinary words), so no secret should be that short; one that a host breaks across lines leaves fragments redaction cannot know. Each real side is given the whole list when it is built (`services.real`). The text is redacted before it is cut, quoted or joined into a sentence, and the one function that does it (`redact.shorten`) is the only place those modules shorten a host's text, so a cut never leaves a piece of a secret. A secret shorter than 8 characters (`redact.MIN_SECRET`) is not used for redaction, because it would turn ordinary words into noise: such a secret is not protected by it. The loader still accepts one.

**The two tokens.** The read-only token is the only one a read can use; the release token is the only one `create_tag` can use, and it is handed to
`create_tag` by the press and held by no read; `create_tag` answers "not asked", with no request, when it is handed a token the client holds for reading, or none. `GitHost` has exactly one write, `create_tag`, which can only POST to `<project>/repository/tags`: tests assert it
on the interface and on every call site of the transport in the real side's module, and tests record the token each call carried. The release token is set on the settings page (write-only, shown
as set or not set, when and by whom), **kept when it is well formed, not tried** (a try would make a tag), and under the destination rule: changing `git_api_url` to
another origin needs every app's release token typed again or cleared in the same form.

**A release in flight** cannot be renamed, moved to another app, given another tag form or recipe, or removed on the settings page (one sentence names the release and its state); its `unsettled` and `flags` may change.
While any release of the project is in flight, no app's git project and not the git host's address can be changed either (the same kind of sentence). The check is made again under the lock the change is committed under, and a press records its approval under that lock.

**After `failed` or `not_known`** the same commit cannot be released again, so while dev still runs that commit the tab has no button. It says that the commit is already released as the tag, that the tag's pipeline can be retried on the
git host, and that a new release needs a new commit on dev. A release that went `live` on the commit dev still runs says the same kind of thing: this commit is live as the tag, and a new release needs a new commit on dev.

**A press or a recheck that names a tab that is not there** answers "There is no release by that name. Nothing was sent." at the top of the page, and keeps nothing under a key made of what was typed.

**A signed-in user who is not a presser** sees each tab's state and record, with what was last kept and its age, but no form, no button and no confirmation, and their opening the page starts no read of the git host.

**Reads of the git host** happen only when the Release Manager is opened, at a press, and while a release is in flight; the view, the status page and their refreshes
never make them, and a project with no release registered makes none at all. Opening: head of `main`, the tags (paged to the end, at most 20 pages: a list still going is not known, never partial), whether
the commit is on `main`, up to two comparisons; a press: head, on-branch, tags, the tag by name, and the write; following: the tag's pipelines.

**What a project sets up on its git host.** Protected release tags that only the release token's identity may create (a tag form such as `v*`), a release token for that identity
with the permission to create tags on that repo, and CI that deploys on a release tag (the tag's pipeline is what is followed). The service cannot check who may create a tag
(a read-only token cannot read the protected-tag list); it can only show the tag's own `protected` field.

**GitLab first.** The real side of `GitHost` is GitLab's REST API: `branches/<branch>`, `commits/<sha>/refs?type=branch&per_page=100` (is the commit on `main`: `main` is among the
branches that contain it; a full page without `main` is not known), `tags` and `tags/<name>`, `pipelines?ref=<tag>`, and `POST tags` with `tag_name`, `ref` and `message`. Another host is another real side of `GitHost`.

### The bubble

A project's dev page includes one line: `<script src="https://qa.<domain>/bubble.js" defer></script>`.

- **Addresses added:** `GET /bubble.js` and `GET /view.js` (no sign-in, `nosniff`, a JavaScript
  type, `Cache-Control: public, max-age=300` from one constant, an `ETag` from the bytes and a 304
  for `If-None-Match`), and the framed form of any page: `/?frame=1`, `/signin?frame=1`; a framed error page carries the frame shell too. An
  unregistered host still gets the empty 404 for all of them. There is no JSON endpoint and no CORS.
- **What a project puts in its content-security policy:** `script-src` and `frame-src` for the QA
  address, nothing else (no `connect-src`: the script fetches nothing).
- **`bubble.js` is answered per host:** `(` the one static body (`qa/static/bubble.js`, the same
  bytes for every project, no name, address, key or token) `)(` that project's `{dev_origins,
  release_url}` as JSON `);`. The JSON is `json.dumps` with `<`, `>`, `&`, U+2028 and U+2029
  escaped. No global is left on the page. `release_url` is `https://<qa_host>/release` when the project has a release registered and `null` otherwise; with it the second button, `Rel`, is a plain link that opens in the top window.
- **The page draws nothing** unless `location.origin` is in `dev_origins`. The bubble is a fixed
  44 px circle, 16 px from the top and left, labelled `QA`, a real link to `https://qa.<domain>/`.
- **Frame or page:** the two hosts are treated as one site when they share their last two labels.
  This is a stated simplification. Under a multi-label public suffix (`co.uk`, say) it can wrongly
  frame two different registrable domains; the browser then withholds the session cookie from the
  frame and sign-in in it fails, so a project in that position must open the view as a page. There
  is no public-suffix list. Same site: an overlay in an `<iframe>` of `/?frame=1`. Otherwise the
  link opens the page.
- **No style element is written.** The bubble's look is a constructable stylesheet on its shadow
  root, and where that is missing the same rules are set one property at a time from script, so a
  host policy without `'unsafe-inline'` in `style-src` does not leave it bare.
- **The panel** is a `role="dialog"` named "QA view" with a visible button labelled "Close the QA
  view". While it is open, focus that leaves the bubble's host is moved back into the frame. In the
  frame, `view.js` focuses the sign-in's first field. A second include of the script draws no second
  bubble, and a script run before `<body>` exists waits for `DOMContentLoaded`.
- **Three messages,** plain strings, each posted with an explicit `targetOrigin` and believed only
  by exact `event.origin`: `qa:ready` and `qa:close` from the view (`view.js`) to the page; `qa:close`
  from the page to the frame. The view posts to the one named origin the browser says is framing it
  (`location.ancestorOrigins`, else the referrer's origin), and to each named origin only when it
  says neither. On close the page hides the panel, removes it 100 ms later so the view has the
  message, and returns focus to the bubble. Escape, the dimmed area, the close button and the bubble
  close it.
- **The page's own policy:** every response of a registered host carries one content-security policy, built in
  `wsgi.content_security_policy`. The page may load and send only what this service serves, whatever its text says (a fault in the
  Markdown renderer then loads nothing). Verbatim, with `<framing>` the project's `dev_origins` (or `'none'`):
  `default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; style-src-attr 'none'; img-src 'self'; connect-src 'self';
  form-action 'self'; frame-src 'none'; base-uri 'none'; object-src 'none'; frame-ancestors <framing>`. The same policy goes
  with every page kind (sign-in, the view, the framed view, a section answered in place, status, harness, settings, the Release
  Manager, the 403, 404 and 500 pages, `view.js`, `bubble.js`, the health check, `chat.js` and every `/chat` answer); they differ only in `frame-ancestors`: the dev
  origins for the view, the framed view, sign-in, status, harness and the section answer, and `'none'` for the Release Manager
  (every path under `/release`) and for everything under `/settings`, with or without `?frame=1`, GET or POST, errors included. In the
  framed view the Settings entry therefore opens in the whole tab (`target="_top"`). Why each allowance exists:
  `script-src 'self'`: the pages' scripts, `/view.js` and `/chat.js`; no page has an inline script. `style-src 'unsafe-inline'`: every page has
  its own `<style>` element (the rules differ page to page, so one served stylesheet would have to merge them; that was left alone
  and the allowance is stated instead); `style-src-attr 'none'` forbids style attributes, and the five in the settings page became
  a class. `img-src 'self'`: no page loads an image; the browser's request for `/favicon.ico` is the only one. `connect-src 'self'`:
  `view.js` fetches a form's own action and `/section?key=...`; `chat.js` posts to its form's own action, `/chat`, and reads the answer as it streams. `form-action 'self'`: every form posts to a path on the service.
  `frame-src 'none'`: the pages frame nothing (the bubble's frame is made by `bubble.js` on the dev site, under that site's policy;
  it loads our framed view, which `frame-ancestors` lets the dev origin do). `base-uri 'none'`, `object-src 'none'` and
  `default-src 'none'` stop everything else, so no font, media, worker, manifest or remote anything. An image drawn from a ticket is a
  link, never an `img`, so it needs nothing from `img-src`. `bubble.js` itself keeps the headers it had (no CORP, no
  `X-Frame-Options`), so a dev page can still run it; this policy governs only what that response would load, which is nothing.
- **The window** is the signed-in page with a list at the top: the QA view, then the project's
  `links`. A slot is a plain link with `target="_top"`; the service never fetches or frames it.
  The frame marker stays through sign-in, sign-out and their redirects.
- **`links`** in a registration: optional, a list of `{"label", "url"}` and no other key. The label
  is 1 to 60 characters. The address is `https`, has no spaces, and its origin is in `dev_origins`.
  A fault names the file and the key and quotes nothing.
- **Tested:** the served scripts, the policy, links, the window's markup, and the decision
  functions of both scripts under `node --test` (run from one Python test; `QA_NODE` or `node` on the path;
  skipped with a reason when neither is found). **Not tested:** the DOM behaviour (the panel, focus, the dimmed area,
  real framing and cookies in a browser).
## Limits and what is not built

Every stated limit, in one list.

- **Pruning and the harness run for what is deployed.** The newest 200 runs of each app are kept (`MAX_RUNS_PER_APP`), and always
  the newest run for the commit the app has deployed, as known when a run is posted. With the dev status not known when runs
  arrive, or a deploy landing after more than 200 later posts, the view says "no result" until the harness runs again. It never
  shows a wrong result.
- **"Ran N ago" trusts the build.** The time shown is the `started` the build reported, not when the run arrived.
- **One process per data directory.** The lock that serialises changes to a project's files is in the process. A second service
  process on the same directories, and the `user` command, do not take it (see "The settings page" and "Add a user").
- **The public-name rule is syntactic.** It reads the address as written. A public-looking name that resolves to an internal
  address is not caught, because the service makes no lookup when it validates.
- **The bubble and the in-place script are not tested in a real browser.** The served scripts, the policy, the links and the decision
  functions are tested; the DOM behaviour (the panel, focus, the dimmed area, real framing and cookies) is not. The first real
  check is on dev.
- **Framing by name.** Two hosts are one site when they share their last two labels; there is no public-suffix list (see "The bubble").
- **What the front door does not rate-limit.** The Caddy build in use has no rate-limit module, and the service does not slow a
  flood down. What limits sign-in tries is the service's own lockout: five wrong passwords for a username lock it for fifteen
  minutes (`LOCK_AFTER_FAILURES`, `LOCK_SECONDS`), charged before the password is checked, so parallel tries do not get more than five.
  Beside it, the server handles eight requests at once (`THREADS`) and hashes at most two passwords at once. What nothing limits:
  - Sign-in tries by address. The lock is by username, so a person who knows a username can lock it for fifteen minutes, and
    someone trying many usernames is not stopped. A sign-in costs about 0.3 s and 128 MiB of the server, whoever sends it, and at most two
    hash at once (about a quarter of a gigabyte); a third waits up to 5 seconds and is told to try again, so a flood is answered "busy" and does not
    use more memory, though it can still slow sign-in for everyone.
  - A flood of made-up usernames can push an unlocked row out of the failure table (10,000 names) and reset a real user's partial
    count. It can never undo a lock.
  - Requests to the sign-in page (it writes nothing), and to the public scripts.
  - `POST /api/status` and `POST /api/harness` beyond their body caps (64 kB and 1 MiB). Both need the project's token.
  - Run it again beyond its per-app interval of 30 seconds (`ASK_AGAIN_S`); only a presser can press it.
- **The board chat**: a message is at most 2,000 characters, a conversation carries at most 20 messages and 12,000
  characters, a person sends at most 6 messages a minute, a project at most its daily ceiling (200 messages a UTC day until a presser sets
  another), at most 3 tickets are read into one conversation, at most `cli.THREADS // 2` answers stream at once and half that per
  project (2 and 1 with 4 server threads; 4 and 2 with 8), and an answer is stopped after 60 seconds. Each limit is one sentence and no call. See "The board chat".
- **No CI.** The install is made by hand. Nothing builds or deploys the image on a push.
- **Not built.** Store submissions (a recipe other than `tag`), a default branch other than `main`, ordering between releases ("must release before"). Secrets are not encrypted at rest (they are in files only the service's user can read). One server only.
- **Not read yet.** The `look` key is kept and no page reads it.

## Developing

### Without Docker

Python 3.11 or newer to install the pinned packages (the Anthropic SDK's HTTP layer, `httpx2`, needs 3.11); the image runs 3.12. The
service's own code still parses and runs on Python 3.9 without the SDK (only the chat's real side needs it; a test checks both).
Install the pinned packages into a virtual environment:

```
python3 -m venv .venv
.venv/bin/pip install -r qa_service/requirements.txt
```

Run the tests from the root of the checkout:

```
.venv/bin/python -m unittest discover -s qa_service/tests
```

Everything under `qa_service/tests/` is Tier 1: no network, no server and no database server
(SQLite on a temporary file only). The `tests/test_try_*.py` files start the try harness's own process on free loopback ports and stop it;
they need no browser, and skip, with the reason, the tests of the TLS front where `openssl` is missing and the tests of `old` and
`upgrade` where the tests are not run in a git checkout that has the harness's history.
They include the file checks on the install files (`tests/test_examples.py`): the examples load through the real loader and hold
placeholders only, and the `Dockerfile`, the run script and the Caddy block say what this file says. The script tests need
Node (`QA_NODE`, or `node` on the path); without it they are skipped with a reason.

To run the service by hand, set the four `QA_*` variables (`QA_LISTEN`, `QA_PROJECTS_DIR`, `QA_SECRETS_DIR`, `QA_DATA_DIR`) to a directory tree prepared as in Install step 2 (owned by your own
user), register a project, and run `bin/qa-service serve`. The session cookie is always sent `Secure`, whatever the scheme, so a test over plain
http must send the cookie by hand (a browser will not keep it).
The first sign-in needs the same: `GET /signin` sets the form's own cookie, `__Host-qa_signin`, and `POST /signin` answers 403 unless that cookie is sent back by hand with the form's `csrf_token`.

### How to try it: the try harness

`tools/try/` starts the service as a person meets it, with stand-ins for everything it touches, so a QA pass and a builder never write
their own start scripts, proxy or test data. It is test support: not in the image, and no part of the service imports it.

- **What runs.** One process per run (`tryserve.py`), started through `qa.cli.main` as the real service is: the service on a loopback
  port; a stand-in for each outside source; a control address; and a TLS front with a self-signed certificate made at start (with
  `openssl`: without it on PATH the run refuses to start and says so; `--no-front` leaves the front out). The front answers
  `qa.<project>.example.test` with the service (an answer sent as it is made, the board chat's, passed on piece by piece) and
  `dev.<project>.example.test` with a made-up dev page that includes the bubble. A connection to the front that does not finish
  its TLS handshake within 10 seconds is dropped, in a thread of its own: it keeps no other request waiting.
- **Each outside source, in memory or through its real reader.** `--board`, `--githost`, `--apps` and `--webhook` each take `fake`
  (the fakes of the tests, in memory: the default) or `http`: the source's real reader (`board_http.py`, `githost_http.py`,
  `appsite_http.py`, `webhook_http.py`) over a stand-in transport that answers only made-up addresses, from the same data, so what a
  host might send (malformed JSON, `\ud800`, a status) goes through the real reading. The chat's model is always a stand-in: the fake one,
  which also fails as the Anthropic SDK does on text it cannot encode (a conversation holding a lone half ends as "The chat could not
  get an answer" before anything is sent; `model {"sdk_encoding": false}` turns that off). Its next answer is set as pieces
  (`model`). Nothing calls Anthropic and no key is used.
- **The standard data** (`tools/try/trydata.py`, `standard`), read once at start so the first page shows all of it. Two projects,
  `north` (ticket prefix `NTH`, board projects App, Website and Planning, apps `app` and `site`, a harness webhook) and `south` (`STH`,
  App and Planning, apps `app` and `worker`; `worker` has no status address, so its status arrives only by `POST /api/status`).
  Tickets waiting in round 1, round 2 and planning, each kind with and without a blocked time; on each project one ticket pressed (QA
  complete: `NTH-6`, `STH-6`) and one held (Accept, the board's answer lost: `NTH-7`, `STH-7`), pressed through the service's own route
  at start; 25 closed tickets with rundowns on `north`, 12 on `south`; an open pull request on `NTH-1`; every app with an address
  answering its dev and live status, dev 3 commits ahead; on each project a presser (`presser`) and a user who may only look
  (`viewer`). `north`'s board reopens a closed ticket on a comment when the ticket has an assignee (W-J15: one nobody holds stays closed, as on Paperclip v2026.1207.0), `south`'s does not; both add a comment they take to the ticket.
- **The lanes' data** (`--with w_j3`, W-J3; not there without it). The stand-in board also answers what the board rebuild reads:
  the company's list of open tickets (`GET companies/<id>/issues?status=todo,in_progress,blocked,backlog,in_review&limit=<n>`: every
  open ticket, labelled or not, in the order they were put on the board, cut at the limit; the statuses in any order) and its goals
  (`GET companies/<id>/goals`: `id`, `companyId`, `title`, `description`, `level`, `status`, `parentId`, `ownerAgentId`,
  `createdAt`, `updatedAt`, as the board's code has a goal; no live board has one yet). Every list row, of the open list and of the
  per-label lists alike (the same keys), carries what the live board's does besides the ticket's own fields: `assigneeAgentId`
  (null: nobody), `status`, `goalId` (null: none), `labels` / `labelIds`, `projectId`, `blockerAttention`, `activeRun`, the
  description cut at 1,200 characters and `descriptionTruncated`. `blockerAttention` has the live board's thirteen keys
  (`attentionBlockerCount`, `blockingTreeLive`, `coveredBlockerCount`, `directBlockerIssueId`, `pendingFinalizeBlockerIssueIds`,
  `reason`, `sampleBlockerIdentifier`, `sampleStalledBlockerIdentifier`, `stalledBlockerCount`, `state`, `terminalBlocker`,
  `terminalBlockerIssueId`, `unresolvedBlockerCount`), decided at each read: an open blocked-by link gives `reason:
  "active_dependency"`, an open child ticket `state: "covered", reason: "active_child"`, each counted in `unresolvedBlockerCount`
  with the first named in `sampleBlockerIdentifier`; a blocker that closes frees the ticket. With no link it has one of the live
  board's two forms: `state: "none", reason: null`, or (on a labelled blocked ticket, P-2 here) `state: "needs_attention", reason:
  "attention_required"` with a `terminalBlockerIssueId`, both with the count 0: only `unresolvedBlockerCount` may be decided by.
  `activeRun` is on list rows only (null: none); its fields are the heartbeat-runs read's, a guess, as no live board's has been
  seen: only that it is not null may be relied on. The single ticket read carries `blockedBy` on every ticket (`[]` with no link;
  a child is not in it) and `blocks`, each entry `id`, `identifier`, `title`, `status`, `displayStatus`, `priority`,
  `assigneeAgentId`, `assigneeUserId`, `scheduledRetry`, `activeRecoveryAction`, resolved or not. A ticket with no link made here
  keeps a `blockedBy`, `blocks` or `blockerAttention` of its own (put there with `set` or by a layer). The layer's `blocked` tickets
  carry `blockedTransitionAt`, the time they were blocked (here their `updatedAt`), as the standard data's blocked waiting and planning
  rows do; `ticket` with `"status": "blocked"` sets none (give it with `set`), and a ticket moved out of `blocked` keeps the one it had.

  *Read on the live board (v2026.1207.0), and held to by the stand-in:* the keys named above (a list row's, `blockerAttention`'s
  thirteen, a `blockedBy` entry's ten, a goal's ten); the label lists' rows with the open list's keys; the two no-link forms; the
  `reason` of a blocked-by link and of a child; a child's `state: "covered"`, counted and not in `blockedBy`; `terminalBlocker` as
  `{id, identifier, title}` or null; `blockedBy` on every single read; `activeRun` on list rows only, null with none; `goalId` null
  with none; the cut at 1,200 with `descriptionTruncated`; the one list's address.

  *Made up by the stand-in, as no live board showed it; build nothing on these, and no test holds them as the board's:*
  - in `blockerAttention` with a link or child open: `state: "blocked"` for a link, `blockingTreeLive: true`, `coveredBlockerCount`
    (the open children), and which ticket `sampleBlockerIdentifier`, `directBlockerIssueId`, `terminalBlocker` and
    `terminalBlockerIssueId` name (the first open link, else the first open child; `directBlockerIssueId` only for a link); a ticket
    with both a link and a child open (the link's form, both counted); the `needs_attention` form's `terminalBlockerIssueId` (the
    ticket's own id); `attentionBlockerCount`, `stalledBlockerCount`, `sampleStalledBlockerIdentifier` and
    `pendingFinalizeBlockerIssueIds`, always 0, null and `[]`;
  - which statuses end a blocker: `done` and `cancelled`;
  - in a `blockedBy` entry: `displayStatus` (the status), `priority` (`medium` unless the ticket has one), `scheduledRetry` and
    `activeRecoveryAction` (null); all of `blocks` (entries as `blockedBy`'s);
  - `activeRun`'s fields, and that it is the newest queued or running run;
  - a goal's values beyond the `id` and `title` given: `level: "team"`, `status: "active"`, `description: ""`, no parent, no owner;
  - the open list's order (as the tickets were put on the board) and that the limit cuts it from the top; its answer to a status
    that is not an open one beside its limit and to a status list with no limit (both go to the older per-status read: here an
    empty list), and to a limit that is no number (`get` refuses that one in a sentence);
  - the single read's `goalId`: there (null or the goal) once a ticket was given a goal or `"goal": null`, absent before; the single
    read has no `blockerAttention`, `descriptionTruncated` or `activeRun` unless a ticket was given one with `set`;
  - the closed list's rows (`status=done&limit=`), which carry none of what a list row has besides the ticket's own fields;
  - (W-J5) the values of four keys seen on a live list row whose meaning was not read: `startedAt` (here the earliest start of any run
    of the ticket, null with none), `lastActivityAt` (its `updatedAt`), `executionRunId` (the active run's id, else null) and
    `checkoutRunId` (always null);
  - `blockedTransitionAt` on the layer's blocked tickets (their `updatedAt`).

  Today's page, which ignores the new fields, is as without the layer: the same tickets, the same counts on `north` and `south`. The layer adds, on both projects (P is `NTH` or `STH`; the other
  board's prefix is the other one), the agents `FW_Parallel_Developer` and `FW_Orchestrator`, the label `fdr_blocked`, two goals
  (`goal-<project>-1` "exec-try-first", `goal-<project>-2` "exec-try-second") and these tickets; with it on, the Archive and the
  accepted list also hold its two closed ones (P-411, P-440):

  | Ticket | Status, label | Held by | Goal | What it is for |
  |---|---|---|---|---|
  | P-401 | `todo` | FW_Parallel_Developer | 1 | not picked up (no run); its description ends `Cut from P-440`; it blocks P-409 |
  | P-402 | `in_progress` | FW_Parallel_Developer | 1 | a run active now; it blocks P-415 |
  | P-403 | `in_progress`, 8 h | FW_Orchestrator | 1 | slow: in progress more than six hours, its last run ended 8 h ago, none active |
  | P-404 | `in_progress` | nobody | none | held by nobody, no run |
  | P-405 | `backlog` | FW_Strategist (another agent) | none | a description longer than the list's cut (`descriptionTruncated`) |
  | P-406 | `in_review` | FW_Refactor_Developer | 2 | In review; a run ended an hour ago; its description names the other board's 401 and P-9999 (no ticket) |
  | P-407 | `in_review` | FW_Paperclip_Lead | none | the Lead's, no label |
  | P-408 | `blocked` | FW_Parallel_Developer | none | blocked with no label and no link: stopped |
  | P-409 | `blocked` | FW_Orchestrator | 2 | blocked by P-401, which is open |
  | P-410 | `blocked` | FW_Parallel_Developer | `goal-<project>-gone` | blocked by P-411, which is closed; its goal is no longer in the board's goals (W-J6: no phase shown) |
  | P-411 | `done` | FW_Parallel_Developer | none | the closed blocker |
  | P-416 | `blocked` | FW_Orchestrator | none | waiting on its child P-417 (count 1, `active_child`; `blockedBy` empty) |
  | P-417 | `todo` | FW_Parallel_Developer | none | the open child of P-416 |
  | NTH-418 (north only) | `blocked`, `fdr_start` | FW_Developer | none | waits for Start; its row counts 1 because of its open child NTH-419 (`active_child`), its `blockedBy` is `[]`, so Start sets it `in_progress` |
  | NTH-419 (north only) | `todo` | FW_Parallel_Developer | none | the open child of NTH-418 |
  | P-2 (standard) | `blocked`, `fdr_qa_1` | FW_Developer | 2 | carries the `needs_attention` no-link form (count 0); W-J6: a section of the stacked list with a phase |
  | P-415 | `blocked`, `fdr_blocked` | FW_Parallel_Developer | 1 | waiting on the founder by label, and blocked by P-402 (open): the label wins |
  | P-420 | `blocked`, `fdr_question` | FW_Parallel_Developer | none | W-J12: asks the founder outside Planning (Open to answer), with no agent's comment |
  | P-440 | `done`, Planning | FW_Strategist | none | a closed planning ticket; its closing comment: "Cut as P-401 and P-409; added to P-402. Not ours: <other>-401 is the other board's, and P-9999 was never made." |

  The standard tickets are in the open list too, with no goal (but P-2), no run and no link. `fdr_start` tickets are W-J1's (`--with w_j1`); the two layers go together (`--with w_j1 --with w_j3`), and W-J1's
  tickets then carry the same shapes. With `w_j3` alone, north's board has `fdr_start` too, for NTH-418.
- **Ticket identifiers in text** (`--with w_j7`, W-J7, with `--with w_j3`): on each board P-1's newest `## What to try` names an open
  ticket with a section (P-2: its card), an open one of the team's with none (P-401: the board), a closed one the Archive keeps
  (P-440), one not kept (P-9999), the other board's 401, look-alikes, one in code and
  one in a link's words, and hostile text around P-401; P-1's description ends `Cut from P-440.`; P-1.2 and P-1-2 wait in round 1 and
  are refused and counted ("2 tickets from the board could not be read.").
- **Its own directory.** Everything is written under the directory given (registrations, secrets, stores, log, pid, certificate,
  browser profiles, screenshots), which must be new or empty and outside the checkout: every run starts with fresh data. The users'
  passwords are in `<dir>/users.json`; each project's harness token (the bearer of `POST /api/harness` and `POST /api/status`) and
  app token (what the service sends an app's status address) in `ctl state` under `tokens`, and in `<dir>/secrets/<project>.json`. `stop` ends the one process whose id is in `<dir>/pids/run.pid`,
  after checking it is still that run's (a `tryserve.py` started with exactly this directory); two runs side by side share nothing. A start that fails (a port in use, a layer refused)
  says why in one sentence and leaves nothing in the directory.
- **What it refuses.** An address or host not under `example.test`, in a registration or in a layer's data (there is no option to name
  one); a bind other than 127.0.0.1; a working directory in the checkout or one already used. The tokens in its secrets files are made
  at random at each start; nothing in it is a real secret, address or project.
- **The page's own periods.** `--short-periods` has the page poll every 2 seconds, back off to at most 8, keep a said sentence 10,
  retry the Archive from 0.3 seconds, and watch a pressed section after 0.5, 1.5 and 4 seconds and a held one every 2, and
  shortens the floors under what a request can cost (W-J8) and the refused-press floor (W-J11) to 1 second each, in step with those watches (`tryserve.SHORT_PERIODS`). They reach the app through the services the harness builds (`Services.page_periods`, which the real
  services never set; the watches as the body's `data-qa-watch`): no setting, registration key or environment variable can change
  them, and without the harness the page is byte for byte as before. No period is under 100 milliseconds: a shorter one is
  refused, from the harness too, as a page with it would ask the service many times a second. The service's own clock-driven waits (the minute between board
  reads on a poll, the two minutes before a press's button comes back, ten minutes before Finish this press, ten minutes before pull
  requests are read again) follow the run's clock: move it, or `read` what you need now.

**A QA pass** runs it with the service's Python (the virtual environment of "Without Docker", above) and, for a browser, a Python of
its own with Playwright (`pip install playwright`) and an installed Chromium it only reads (`PLAYWRIGHT_BROWSERS_PATH`):

```
PY=<the service's venv>/bin/python; T=qa_service/tools/try/tryrun.py
$PY $T start --dir <scratch>/run1 --short-periods [--board http --githost http --apps http --webhook http] [--with <scratch>/mine.py]
$PY $T ctl --dir <scratch>/run1 ticket '{"project":"north","identifier":"NTH-60","round":"2"}'
$PY $T stop --dir <scratch>/run1
```

A ticket added or changed is read at once: it is on the next page.

```python
import sys; sys.path.insert(0, "qa_service/tools/try")
from trybrowser import TryBrowser
with TryBrowser("<scratch>/run1") as browser:                 # PLAYWRIGHT_BROWSERS_PATH, or browsers="<dir>"
    opened = browser.open("north", user="presser")            # script=False, user="viewer", framed=True, path="/?tab=p-p1&sub=archive"
    opened.tickets(); opened.count_tickets()                  # the identifiers a person sees now (hidden panes left out)
    opened.chat("What is waiting?")                           # opens the chat panel, asks, returns the answer as drawn
    opened.press("NTH-1", "QA complete")                      # the ticket's text afterwards
    opened.note("NTH-3", "a note"); opened.press("NTH-3", "Save note"); opened.notify("NTH-3")
    opened.show_tab("Planning"); opened.show_archive(); opened.send_to_team("NTH-125")
    opened.hide(); opened.show()                              # a hidden tab, emulated (headless Chromium never hides one)
    opened.card("NTH-4"); opened.open_card("NTH-2")           # W-J5: a card on the six-lane board (wide), by its WHOLE identifier
    opened.card_button("NTH-4", "Accept")                     # a card's Start or Accept (buttons); "Open to try" is a link: open_card
    opened.shot("after")                                      # <dir>/shots/after.png
```

Every `open` has a fresh profile (`<dir>/browser/<project>-<user>-...-<n>`), so it signs in afresh however many scripts ran before;
`profile=opened.profile` opens one again, already signed in. The tickets and buttons are found by role and name (an article holding
the identifier; the button's name), so the helper is about what a person sees, not the markup. On the six-lane board (wide) a
person sees cards, and a ticket's section only while its card is open: there `tickets()` gives the identifiers of the cards shown, in
the lanes' order, `ticket(identifier)` (and so `press`, `note`, `notify`) finds the open card's section and says to `open_card` it
when it is not open, `open_card(identifier)` opens one by its identifier link ("Open to try" and "Open to answer" are links, not
buttons, so no role lookup for a button finds them), and `card_button(identifier, name)` is a card's own Start or Accept. `tickets()` and `count_tickets()`
count tickets (articles carrying an identifier), a pressed or held section's ticket among them: the tab's own count is of the tickets
waiting, so it may be less (the standard data's App tab on `north` says 5 where `count_tickets()` is 6: `NTH-6` is pressed);
`count_visible(locator)` counts whatever the locator matches that is visible, so
`count_visible(view.get_by_role("article"))` also counts the New Ticket box, an article with no identifier (on the Planning tab, one
more than `count_tickets()`). `chat(text)` uses the panel's dialog ("Ask about the board"), its text box and its
Ask button, and returns the conversation's last entry once it has stopped growing for 1.5 seconds, as drawn: its speaker's label
and the answer ("Chat An answer, in two pieces."). Wait with `opened.wait(ms)` (the page's
own timer): `time.sleep` in a helper script holds Playwright's callbacks and the page's timers with it. The browser is started with
`--host-resolver-rules="MAP *.example.test 127.0.0.1:<front port>"` and certificate errors ignored, so the page is on
`https://qa.north.example.test/`: an https origin with no port, as the session cookie and the Origin check need. It launches the
full Chromium build (`channel="chromium"`, headless unless asked otherwise), not the headless shell: on some machines the headless
shell draws no animation frames, so every click waits for its element to be "stable" and times out (`playwright install chromium`
installs both).

**The control** (`tryrun.py ctl --dir D ACTION [JSON]`; a JSON body makes it a POST) answers on 127.0.0.1 only and only with the run's
token, which `ctl` reads from `<dir>/run.json`; against a run that is stopped it says so. Without `ctl`: the token goes in the
`X-Try-Token` header and nowhere else (`curl -H "X-Try-Token: <token of run.json>" http://127.0.0.1:<ports.control of run.json>/state`;
a POST adds `-d '<JSON>'`). Every answer says `clock_offset`, how far
the run's clock is ahead. The actions, named in `tools/try/trycontrol.py`:

| Action | Body | Does |
|---|---|---|
| `state` | (GET) | the run: sources, options, ports, hosts, the seeded pressed and held tickets, each project's tokens |
| `clock` | `{"forward": 120}` | moves the clock of the service and the board forward |
| `board` | `{"project", ...}` with any of `"fail": {"who_am_i": "words"}`, `"refuse": {"update_issue": {"status": 422, "body": {"message": "ticket is locked"}}}`, `"dead": true`, `"sleep": {"issue": 3}`, `"issue_fails": {"id-NTH-7": "words"}`, `"answer_lost": {"update_issue": "update without its comment"}`, `"write_lost": [...]`, `"slow": [2, 50]`, `"comments_land"`, `"reopens_on_comment"`, `"blocked_at"`, `"goals": [{"id": "g-1", "title": "exec-one"}]` (W-J3: the company's goals, each with `id` and `title` and any other of a goal's fields, the rest made up; `[]`: none), `"filler": 30` (W-J3: that many open filler tickets, `<prefix>-7001` up, so the open list comes back full at a limit up to what it holds; `0` takes them away), `"label": "fdr_start"` (W-J14: makes that label on the board, as when a board first gets it: it joins the board's own labels, which `ticket ... "round": "start"` alone does not do; `fdr_start` or `fdr_blocked`; the answer's `labels` are the board's), `"lands_late": "NTH-97"` (needs an update that reached the board: hold the press with `slow`, not `write_lost`, before it; the last update sent for that ticket lands now, its comment with it; an update the board already applied is not applied again, as the comment is the real board's second write and changes nothing else) | how the stand-in board answers; GET `board?project=north` says how it is set (see below) |
| `ticket` | `{"project", "identifier", "round": "1"\|"2"\|"planning"\|"start"\|"closed"\|"none", "set": {"title", "status", "updatedAt", "blockedTransitionAt", ...}, "comment": {"body", "authorType"}, "read": false}`; and (W-J3) any of `"assignee": "FW_Orchestrator"` (an agent's name; `null`: nobody), `"status": "in_progress"` (an open status), `"blocked_by": ["NTH-401"]` (W-J1, W-J3: the tickets it waits on, `[]` for none; its list row's `blockerAttention` and its single read's `blockedBy`, which the Start press reads again, follow where they stand), `"children": ["NTH-417"]` (the child tickets it waits on; `[]`: none), `"goal": "goal-north-1"` (`null`: none), `"run": "active"\|"finished"\|"none"` with `"run_hours"` | adds or changes a ticket (labels follow its round; `start` is `fdr_start`, which only the `w_j1` and `w_j3` layers put on north's board; `"none"` takes them off and leaves it open), then the service reads it (`"read": false`: not yet); the answer has the ticket as kept, its `row` in the open list (null when closed) and its `links` (`blockedBy`, `blocks`): those two are only under `links`, never in `ticket` or `row`, and are the links made here with `blocked_by` (a list a ticket was given with `set` or by a layer is in `ticket`; `get issues/<id>` is the single read as the service gets it, with both); GET `ticket?project=north&identifier=NTH-1` reads it with its comments |
| `read` | `{"project", "kinds": ["view"]}` | the service reads now, in the control's own thread, and answers when every read has ended: `view` (what an open reads, the lanes' step among it), or any of `board`, `runs`, `apps`, `pulls` and `archive` (these two whatever their age), `accepted`, `git`, `lanes` (W-J4). Its answer's `kept` is when the waiting list kept now was read, `null` when none is kept (after `forget`, a read of kinds that do not read it) |
| `switch` | `{"project", "name", "on"}` | a feature switch of one project, as the settings page sets it; none is declared since W-J16, so every name is refused in a sentence |
| `counts` | (GET), `{"reset": true}` | the board's calls by name, per project, since the start (the start's own reads are not counted) or the last reset. A name is there only once it was called: a run nobody has opened a page of answers `{}` for each project. To compare before and after, open a page or `read` first, so that "before" holds the calls you compare |
| `raw` | `{"source": "board"\|"git"\|"app"\|"webhook", "project", "status", "body", ...}`, `{"source", "project", "clear": true}` | with that source on `http`, it answers exactly that status and body (`body` is text, the bytes of the answer, not a JSON value): the board a `"path"` (after `/api/`) for `"method"` GET, POST or PATCH; the git host a `"path"` after its API root without the query (`projects/north%2Fapp/merge_requests`); an app its `"app"` and `"environment"`; the webhook its POST. A body of megabytes is too long for a command line: post the JSON to the control address itself (`curl -H "X-Try-Token: ..." --data-binary @body.json http://127.0.0.1:<ports.control>/raw`, as under "The control") |
| `model` | `{"project", "pieces": ["A split ", "\ud83d", "\ude00", " pair."], "delay_s": 0.5, "sdk_encoding": true}` | the chat model's next answers, streamed one piece at a time (a pause before each); with `sdk_encoding` (the default) a conversation holding a lone half fails before it is sent, as the SDK does |
| `pull` | `{"project", "repo", "number", "identifier", "state": "open"\|"merged"\|"closed"}` | a pull request on the stand-in git host, on the ticket by the prefix rule |
| `scenario` | `{"name": "planning", "project", "identifier", "blocked": true}`, `{"name": "held-closed" \| "held-landed" \| "held-no-comment", "project", "identifier", "note"}` | a planning ticket (the Strategist's, `fdr_question`, the Planning project), with or without a blocked time; a held Accept: nothing of it reached the board and another hand closed the ticket, all of it reached the board and another hand closed the ticket, or its update was applied and its comment never written (below); W-J20, `{"name": "claim-unwritten", "project", "identifier", "note"}`: a Notify the board took whose outcome the store could not write (the ticket waits in round 1; its note is on it once, its draft claimed and drawn nowhere for 45 s; `clock {"forward": 46}`, then the page's next poll or a load draws it held, "may already have been sent", with Send again, which posts it once, and Discard these notes) |
| `forget` | `{"project", "tables": [...]}` (all by default) | deletes what the store keeps of what the service read (the waiting, accepted and Archive lists, pull requests, counts, branches, asked statuses, release facts, the lanes' read `open_tickets`): the next open finds no list kept, as on a first start. Posted statuses, presses, drafts, notes and sessions stay |
| `kept` | `{"project", "table": "board_list"\|"accepted_list"\|"archive_list"\|"repo_pulls"\|"release_facts"\|"open_tickets", "key", "body"}` | **test only**: writes `body` (text, JSON or not) exactly as that kept list, read now (`key`: the repo, or the release's name, of the two kept per key), as an earlier version might have left it. Its answer says `read_as_kept`: whether the service reads that body as what is kept; `false` means the service treats it as nothing kept (not the shape it writes, or text the cleaning would change) and reads its source again. GET `kept?project=south&table=board_list` (`&key=app` for the two kept per key) answers the body kept now, as text, to change and write back, with `read_at`, `problem` (why the latest try failed; `""` when it did not) and `tried_at` |
| `get` | `{"project", "path"}` (W-J3 fix-1) | the stand-in board's answer to a GET of `path` (after `/api/`, with its query), through the same transport and reader path the service's `--board http` reader uses: `status` and `body` (the JSON as the board gives it; `text` instead when it is not JSON; `status` null and `no_answer` when the board did not answer, `dead` or a `sleep` as long as a read's 5 s). Read-only: a `method` other than GET is refused in a sentence. Not counted in `counts`, and it moves nothing the service reads, so a pass can look without changing what it measures; `fail`, `dead`, `sleep` and `issue_fails` apply as to the service. `--board fake` and `--board http` answer alike, except that a `raw` answer (which needs `http`) is what `get` shows there. The open list `c get '{"project":"north","path":"companies/co-north/issues?status=todo,in_progress,blocked,backlog,in_review&limit=500"}'`; a label's list `c get '{"project":"north","path":"companies/co-north/issues?labelId=label-1"}'`; one ticket (the single read, with `blockedBy` and `blocks`) `c get '{"project":"north","path":"issues/id-NTH-409"}'`; the goals `c get '{"project":"north","path":"companies/co-north/goals"}'`; its comments `c get '{"project":"north","path":"issues/id-NTH-415/comments"}'` (south: `co-south`, `STH`) |
| `front` | `{"hold": {"path": "/press", "seconds": 40, "method": "POST", "when": "before"}}`, `{"hold": null}`, `{}` (or GET) | W-J3: the TLS front holds that request (the path without its query) for that many seconds (at most 110), really waiting: `before` sends it on to the service late, `after` gives the browser the service's answer late; a press's POST held past its own 30 s. Every answer says `hold` and `held`: how many requests it has held since that hold was set. A call with no `hold` key only reads and changes nothing; `{"hold": null}` clears it, and `held` then still says what the cleared hold held, until the next hold is set (from 0). A hold while one is in force is refused in a sentence: clear it first. A run started with `--no-front` refuses it |
| `restart` | `{}` | the service built again from its files and store, as after a restart; the board, the clock and the options are kept, and a timer the old app had asked for does nothing |

There is no action that runs code: what a pass needs and the control lacks is said in its return, and added here.

**What each board setting shows.** `fail` (a read or write answers that sentence) and `dead` (every call fails at once as one the
board did not answer, "did not answer within 5 seconds"; no clock is moved) show on the next read: with a list kept, the page keeps it
and says "The board could not be read ... so this is the last list it gave: <why>"; with none, "The board cannot be reached". `read`
reads a board that is up again at once; a page opened with no list kept waits 10 seconds of the run's clock after a failure. `sleep` really
waits before a call; a wait as long as the reader's (5 seconds for a read, what is left of a press's 30 for its update) is not
answered at all, as `dead` says it. `refuse` answers a write with that HTTP status and JSON body in both board modes, as the real reader
says it ("updating the ticket could not be done: the board answered HTTP 422: ticket is locked"; 502, 503, 504 and the CDN's 52x are
a lost answer, not a refusal); nothing is written. `slow` is the fake's own model of a board that applies a press's update late
(W-H4): it shows only on a press, moves the run's clock instead of waiting (by at most the press's 30 seconds; `clock_offset` says
by how much), and a press whose update lands after its budget is held. A lost answer names what reached the board (W-H15; there is
no shorthand, and a list is refused): `answer_lost` is `{"update_issue": "update without its comment" | "comment and label",
"add_comment": "comment", "create_issue": "ticket"}`, the answer lost after that much was done; `write_lost` (a list of calls) is nothing
reached the board, no answer. A press is one request and the real board does it as two writes, the update first and its comment after
(above, "Landed means its own comment is there"), so "the comment without the update" is not a state one press leaves on the real
board and cannot be set; `comments_land` and `applies_updates` are about writes the board answered, never a lost one;
`answers_whole` (off by default) answers such an update with the ticket whole, as the live board does, so a ticket given a long
description (`ticket` with `"set": {"description": ...}`) keeps its press's answer cut at 2000 characters (W-J2 fix 1). A press
stays held while its own comment cannot be seen (the label on or gone, until a read made two minutes or more after the service stopped
waiting): `write_lost`, `slow`, `issue_fails` (reading that one ticket fails), or `answer_lost` with "update without its comment" (two
minutes on, a read that has the ticket in hand says the press itself landed and gives the note back); with "comment and label" it
settles at the press's own re-read. `slow` still takes its two times in either order: with the comment first it shows a state one
press does not leave on the real board (W-H4's "its comment is on the ticket, the label not yet changed", and Finish this press). `reopens_on_comment` is per project, in the same action. The open list and the goals (W-J3) are reads like the others, by the names
`open_tickets` and `goals`: `fail`, `dead`, `sleep` and `counts` apply to them (`"fail": {"open_tickets": "words"}` fails that read
alone, the label lists reading as before).

**Recipes** (paste into a QA brief; first `c() { "$PY" "$T" ctl --dir <scratch>/run1 "$@"; }`, a function, as zsh does not split a
variable into words):

- *Refuse a write:* `c board '{"project":"north","refuse":{"update_issue":{"status":422,"body":{"message":"ticket is locked"}}}}'`,
  press, and `c board '{"project":"north","refuse":{}}'` after. The same for `add_comment` (Notify, Send to team) and `create_issue`.
- *A refused press repeated at once* (W-J11): refuse `update_issue` as above, `c counts '{"reset":true}'`, press the same button
  again and again: the first reaches the board (and, for a 400, 404 or 422, the second and the third in a browser, whose page reads
  the lists between; the second only when nothing reads them); the rest within the floor (1 s with `--short-periods`, 5 s without,
  counted from the last one that reached the board) say "The board refused QA complete on NTH-1 N seconds ago, so this press did not
  ask it again; pressing again in M seconds or more asks it." and `c counts` shows no more `update_issue`. An open page reads on its
  own meanwhile (a held ticket's `issue` and `comments` every 5 s, the lists every 10): count `update_issue`, not every call. Then
  `c board '{"project":"north","refuse":{}}'` and press after the floor: it lands. A slow refusal: add `"sleep":{"update_issue":3}`
  to the same `board` call; the sleep is waited first.
- *Delete or change a draft being sent* (W-J11): `c board '{"project":"north","sleep":{"add_comment":8}}'`, two pages of the same
  presser on one ticket with a saved note, Notify the team in one, Delete this draft (or Save the change) in the other within the 8
  seconds: "That note is being sent to the team just now, so it was not deleted."; `c board '{"project":"north","sleep":{}}'` after.
- *A raw body per source* (start with that source on `http`): board `c raw '{"source":"board","project":"north","path":"companies/co-north/issues?labelId=label-1","status":200,"body":"[{"}'`;
  git `c raw '{"source":"git","project":"north","path":"projects/north%2Fapp/merge_requests","status":200,"body":"[{\"iid\":9,\"state\":\"merged\",\"source_branch\":\"NTH-3-x\",\"title\":\"T\\ud800\",\"web_url\":\"https://git.example.test/north/app/-/merge_requests/9\"}]"}'`;
  app `c raw '{"source":"app","project":"north","app":"app","environment":"dev","status":200,"body":"{\"app\":\"app\",\"environment\":\"dev\",\"commit\":\"0123456789abcdef0123456789abcdef01234567\",\"committed_at\":\"2026-12-02T21:14:00Z\",\"deployed_at\":\"2026-12-03T06:40:00Z\",\"version\":null,\"flags\":[{\"name\":\"fl\\ud800ag\",\"ticket\":\"NTH-1\",\"added\":\"2026-12-01\"}]}"}'`
  (dev: `version` null and `flags` a list of `{"name", "ticket", "added"}`; production: `version` text and `flags` null; the commit 40
  hex digits; the flag is drawn under "Still behind a flag" on the view);
  webhook `c raw '{"source":"webhook","project":"north","status":503,"body":""}'`; then `c read '{"project":"north","kinds":["pulls","apps"]}'`
  (the webhook is asked by Run it again on the harness page).
- *A posted status:* `POST https://qa.south.example.test/api/status` with `Authorization: Bearer <tokens.south.harness_token>` and the status
  JSON for `worker`.
- *A held press with the ticket closed:* `c scenario '{"name":"held-closed","project":"north","identifier":"NTH-95","note":"rode with the accept"}'`.
  The Accept is held with the note riding, the board closed the ticket by another hand (in the closed list, in no label's list, nothing of
  the press on it), reading it fails, and the Archive (read) shows it with "These notes of yours were written in the Final
  accept ...". `c clock '{"forward":130}'` then `c read '{"project":"north"}'`: the press's comment is found not to have reached the ticket
  (W-H15), the Archive block says "The comment of Accept did not reach NTH-95, which has left the round (by this press or by another
  hand: the board shows where it stands), so the notes ..." and offers the note again with Notify the team; nothing was posted, and the
  note is not recorded as sent. Back in the round (W-H15 fix-1): `c ticket '{"project":"north","identifier":"NTH-95","round":"2"}'`,
  reload: the section offers Accept again and says nothing of the earlier press except, to the presser who still keeps its note, "The
  comment of an earlier press of NTH-95 (Accept) did not reach the ticket, which had left the round then, so the notes ..."; to
  `viewer`, or once the note is deleted or sent, nothing.
  Notify answers "Nothing was sent: this page could not confirm ..." while the ticket cannot be read: `c board '{"project":"north","issue_fails":{}}'`
  first, and it sends the note as one QA notes comment. Its twin, `"name":"held-landed"` (another identifier, e.g. NTH-96), is the same
  with all of the press on the board (its comment and the label change, the answer lost): the scenario's own read settles it done, and
  the note is on the ticket once (`c ticket` shows it). The third, `"name":"held-no-comment"` (e.g. NTH-97), is the real board's partial
  state: the press's update applied (in progress, handed on, `lead_review`) and its comment never written, nobody else touching the
  ticket. `c board '{"project":"north","issue_fails":{}}'`, `c clock '{"forward":130}'`, then **open the view** (it settles the press by
  reading the ticket itself; `c read` is the board step, which has only its lists and records the generic form): the press stands as done
  (W-H16), and its pressed section shows "Accept — pressed by presser ... This round cannot be pressed again.", the "where it is" line,
  and "Accept itself landed on NTH-97 (it was handed on and in progress when it was read, as the press sets it), but its comment did not
  reach the ticket, so the notes ..." above the note, offered with Notify the team (with `"note": ""` the sentence ends at "the ticket." and there is
  nothing to send); it says so on every draw, to `viewer` without the part about the notes, until the section ends. Its comment landing
  late: `c board '{"project":"north","lands_late":"NTH-97"}'`, `c read '{"project":"north","kinds":["board"]}'`: the note goes (it is
  in the comment, once) and the page says "The comment of Accept reached NTH-97 after all ...". The upgrade: leave `issue_fails` on,
  `c clock '{"forward":130}'`, `c read '{"project":"north","kinds":["board"]}'` (the generic "did not reach" form, no pressed section),
  then `c board '{"project":"north","issue_fails":{}}'` and `c read '{"project":"north","kinds":["accepted"]}'` (lead_review's list has
  the ticket in hand): the next open shows it standing as done. Back in the round: `c ticket '{"project":"north","identifier":"NTH-97",
  "round":"2"}'`, reload: the section offers Accept again and says of the earlier press only, to the presser who still keeps its note,
  "An earlier press of NTH-97 (Accept) itself landed (it was ... when it was read ...) ..." (nothing with `"note": ""`). The earlier
  press's comment landing late there: `c board '{"project":"north","lands_late":"NTH-97"}'` (the comment alone: the ticket stays in
  the round), `c read '{"project":"north","kinds":["board"]}'`, reload: the draft goes (its words are in the comment, once) and the
  section says, to the presser only and for a day, "The comment of an earlier press of NTH-97 (Accept) reached the ticket after all
  ..." in place of the "did not reach" sentence, also after a new Accept from that section (which carries no note: the note is on
  the ticket once). Closed by another hand after that (`c ticket '{..., "round":"closed"}'`) it is said in the ticket's Archive
  block (the scenario reads the Archive), or at the top of "Notes on tickets that are no longer waiting" while the Archive has not read it.
- *The lanes' tickets* (start with `--with w_j3`; with `--board http` the service's reader goes through the stand-in's HTTP):
  hand a ticket to someone else `c ticket '{"project":"north","identifier":"NTH-401","assignee":"FW_Orchestrator"}'`, to nobody
  `c ticket '{"project":"north","identifier":"NTH-401","assignee":null}'`; move it `c ticket '{"project":"north","identifier":"NTH-401","status":"in_review"}'`;
  block it `c ticket '{"project":"north","identifier":"NTH-404","blocked_by":["NTH-402"]}'` (`[]` unblocks); have it wait on a
  child `c ticket '{"project":"north","identifier":"NTH-404","children":["NTH-401"]}'` (`[]`: none); close its blocker
  `c ticket '{"project":"north","identifier":"NTH-402","round":"closed"}'` (its `blockerAttention` count is 0 at the next read; the
  closed ticket is in the Archive's list); give it a phase `c ticket '{"project":"north","identifier":"NTH-404","goal":"goal-north-2"}'`
  (`null` takes it off); a run `c ticket '{"project":"north","identifier":"NTH-404","run":"active"}'`, one that ended 7 hours ago
  `c ticket '{"project":"north","identifier":"NTH-404","run":"finished","run_hours":7}'`, none `"run":"none"`; a board with other
  goals `c board '{"project":"south","goals":[{"id":"g-9","title":"exec-other"}]}'`, or none `"goals":[]`; the open list full at the
  service's limit: `c board '{"project":"north","filler":600}'`, a number at least the limit the service asks (back with
  `"filler":0`); the service asks 500 (`lanes.OPEN_LIMIT`), and reads the open list at every refresh (W-J4). To see a row as the service would be given it, read it with `get` (the control table above: the open list, a label's list,
  `issues/<id>`, the goals, the comments), in either board mode and without counting. A malformed list: start with `--board http` and `c raw` it at the path exactly as the service's reader asks it
  (after `/api/`, its query as that reader writes it, commas quoted or not, and its limit), which `raw` matches letter for letter. Its
  `"body"` is text, the answer's bytes as written (a JSON list goes in as a string: `"body":"[{\"id\":\"x\"},7]"`), never a JSON value.
- *The lanes' read* (W-J4; start with `--with w_j3`): `c read
  '{"project":"north"}'`, then what the service keeps of it with `c 'kept?project=north&table=open_tickets'`: its `body` is the kept
  JSON as text (`tickets`, each with `lane`, `holder`, `blockers` and `blocker`, `goal`, `run_active`, `run_seen_at`, `lane_since`,
  `waited_from`, `at_least` and `tab`; `came`, `full`, `unreadable`, `goals`, `goals_problem`, `absent`), and beside it `read_at`,
  and `problem` and `tried_at`: why the latest read of the list failed ("" when it did not) and when it was tried; `c counts` shows its two calls (`open_tickets`, `goals`) beside today's, and `c read
  '{"project":"north","kinds":["lanes"]}'` reads it alone. Fail one: `c board '{"project":"north","fail":
  {"open_tickets":"words"}}'` (or `"sleep":{"open_tickets":5,"goals":5}` for a board that does not answer them): today's list, apps and
  page are read as before, and `kept` keeps the last read with the failure beside it.
- *The six-lane board* (W-J5; start with `--with w_j3 --with w_j1`):
  `c read '{"project":"north"}'`, open the view at 1100 px or wider. A card on the move:
  `c ticket '{"project":"north","identifier":"NTH-404","status":"in_review","assignee":"FW_Refactor_Developer"}'`, then `c clock
  '{"forward":70}'` for the poll's next read. A list that comes back full: `c board '{"project":"north","filler":600}'`.
- *A board that first gets `fdr_start`* (W-J14; a run without `--with w_j1`): `c board '{"project":"north","label":"fdr_start"}'`, `c ticket
  '{"project":"north","identifier":"NTH-70","round":"start"}'`, then `c clock '{"forward":70}'` and `c read '{"project":"north"}'`: the
  stacked list shows nothing of it until the hourly labels ask (`c clock '{"forward":3700}'`, `c read`) or `c restart '{}'` when the open list is not read (`c board '{"project":"north","fail":{"open_tickets":"x"}}'`);
  otherwise its card is there at the first read ("Its Start button will be here...") and its Start at the second.
- *Take a ticket's labels off:* `c ticket '{"project":"north","identifier":"NTH-1","round":"none"}'`: open, in no label's list (off
  today's page), in the open list; a closed ticket comes back `todo`. To have a ticket leave the board's open tickets, `"round":"closed"`.
- *A press held past its 30 s* (a run with the front): `c front '{"hold":{"path":"/press","seconds":40}}'`, press in the browser: the
  front holds the POST 40 s before the service gets it (`"when":"after"`: the service presses at once, and the browser gets its answer
  40 s late); `c front '{}'` during or after says `held` (1 once the POST came), `c front '{"hold":null}'` after. While the press is
  held, the page shows the ticket's text unchanged and its buttons, disabled while the request is in flight, and a line after the
  buttons saying the press is on its way (W-J9): that is the service's page as it is (`view.js`), the harness only delays the request.
  Any post can be held the same way (`/note`, `/notify`, `/finish`, `/harness/again`). A request that fails: hold it, then stop the
  run (`$PY $T stop --dir <scratch>/run1`: the front and the service go together) before the hold ends; the page's request then gets
  no answer. With script on (the default), `opened.press`
  returns 2 s after its click however long the hold: nothing of Playwright's needs raising. With `script=False` the press is a form
  post the browser follows, and the click waits for it: under a hold longer than Playwright's 30 s, `opened.press` raises
  `TimeoutError`. Click it yourself with a longer wait, `opened.ticket("STH-2").get_by_role("button", name="QA complete",
  exact=True).click(timeout=60000)`, which returns when the held answer has come.
- *Finish this press offered:* `c board '{"project":"south","slow":[2,5000]}'` (the press's comment lands 2 s after it, the rest of
  the update far later than the clock is moved), press (QA complete on STH-1: "... the board's answer was lost, but its comment is on
  the ticket, so it landed"), `c board '{"project":"south","slow":null}'`, `c clock '{"forward":700}'` (past the ten minutes),
  `c read '{"project":"south"}'`, reload: the section says the board recorded the comment but did not finish the rest, and offers
  **Finish this press**. `write_lost` and `answer_lost` do not give it (no comment of the press with the label still on), and
  `"slow":[2,50]` lands by itself before the ten minutes.
- *A planning ticket:* `c scenario '{"name":"planning","project":"north","identifier":"NTH-90","blocked":true}'`.
- *The Start press* (W-J1): start with `--with w_j1`, then `c read '{"project":"north"}'`. North's App tab shows NTH-60 (no blocker) and NTH-61 (waits on NTH-62, open) as Not started, before
  the QA tickets; the Website tab NTH-63. South's board has no `fdr_start` label: nothing of it is drawn there. Close the blocker:
  `c ticket '{"project":"north","identifier":"NTH-62","set":{"status":"done"}}'`; give a ticket one:
  `c ticket '{"project":"north","identifier":"NTH-60","blocked_by":["NTH-62"]}'` (the page drawn before it still says none, and the
  press decides by its own read). The stand-in answers the press as the board does: the update (labels; status and assignee only when
  sent), then its comment. It does not start a ticket by itself when its blocker closes, as the real board does.
- *A chat send with a half fails as with a real key:* post the chat a conversation holding `\ud800` (as `JSON.stringify` writes a lone
  half); the answer is the stop line "The chat could not get an answer. Send it again to ask again." and the log says "the model's call
  ended as failed (UnicodeEncodeError)". `c model '{"project":"north","sdk_encoding":false}'` lets the half through.
- *A split emoji from the model:* `c model '{"project":"north","pieces":["A split ","\ud83d","\ude00"," pair."],"delay_s":0.5}'`, then
  ask the chat ("Ask about the board").
- *No list kept* (a first start, or a store from before): `c forget '{"project":"south"}'`, then open the page (it reads the board in
  its request); with `c board '{"project":"south","dead":true}'` first, the page says "The board cannot be reached".
- *A kept body from before.* The smallest body of each table that the service reads as kept (the answer says `"read_as_kept": true`):
  the waiting list `c kept '{"project":"south","table":"board_list","body":"{\"labels\": {}, \"projects\": {}, \"tickets\": []}"}'`;
  the accepted tickets of the status page `c kept '{"project":"south","table":"accepted_list","body":"[{\"identifier\": \"STH-50\", \"title\": \"Accepted before\", \"project\": \"App\", \"updated_at\": null}]"}'`;
  the Archive `c kept '{"project":"south","table":"archive_list","body":"{\"entries\": [{\"id\": \"id-STH-51\", \"identifier\": \"STH-51\", \"title\": \"Closed before\"}], \"projects\": [], \"cut\": false, \"unreadable\": 0}"}'`;
  a repo's pull requests `c kept '{"project":"south","table":"repo_pulls","key":"app","body":"[{\"repo\": \"app\", \"number\": 3, \"state\": \"open\", \"branch\": \"STH-1-before\", \"title\": \"Kept before\", \"diff_url\": \"https://git.example.test/south/app/-/merge_requests/3/diffs\"}]"}'`;
  a release's facts (a project with `releases` registered; the standard data has none) `c kept '{"project":"south","table":"release_facts","key":"app","body":"{\"dev\": \"0123456789abcdef0123456789abcdef01234567\", \"head\": null, \"on_main\": null, \"tags\": null, \"behind\": null, \"since\": null, \"problems\": [], \"capped\": false}"}'`.
  For a real one to change, read what the service itself kept: `c 'kept?project=south&table=board_list'`. A body the service does not
  read (`{"tickets": []}`, `[]`, a text holding half of a character) answers `"read_as_kept": false`: the page is then as with nothing
  kept. To see the kept list on the page while the board is down: `c kept ...`, `c board '{"project":"south","dead":true}'`,
  `c clock '{"forward":600}'`, `c read '{"project":"south"}'`, open the page: "... so this is the last list it gave".
- *A store written by an earlier commit, reopened by the current code:* `$PY $T old --dir <scratch>/up --commit <commit> --no-front`
  (its harness, from `git archive <commit> qa_service` into `<scratch>/up/code`, runs on `<scratch>/up/run`; drive it with
  `$PY $T ctl --dir <scratch>/up/run ...`: the standard data, its kept lists and pull requests, its seeded pressed and held tickets are
  there), then `$PY $T upgrade --dir <scratch>/up --draft north:NTH-3:2:a note [start options]`: the draft is saved through the old
  run's own routes, the old run is stopped, and the current code starts on the same data directory (`run.json` says `"reused": true`;
  same users and passwords; registrations and secrets written again as this version has them; nothing pressed at start). What it
  cannot do: the old run's board, git host and model are in memory, so the current run builds the standard data again (a ticket the old
  run added is gone, what it kept of it stays in the store); and a commit from before the harness has none (`old` says so): drive that
  commit's code through its own `qa.cli.main` with the fakes (`services_factory`, `serve_fn`), writing a data directory of your own.
- *A board that is down, then up:* `c board '{"project":"south","dead":true}'`, `c read '{"project":"south"}'`; then `"dead":false`
  and `c read '{"project":"south"}'` again.
- *Data of your own:* a file outside the checkout, `import trydata` and `def layer(world): trydata.waiting(world.boards["north"],
  world.now, "NTH-300", "1", title="mine")`, given as `start --with <scratch>/mine.py`.

**Things that are easy to miss.**
- `tryrun.py old` takes no `--with`: it starts the old commit's harness with the standard data only. For an old run with a data
  layer, start that commit's own harness from the code `old` would unpack, in the same places: `mkdir -p <scratch>/up/code`, `git
  archive <commit> qa_service | tar -x -C <scratch>/up/code`, then `$PY <scratch>/up/code/qa_service/tools/try/tryrun.py start --dir
  <scratch>/up/run --with <layer> [start options]` (a layer that commit has). Drive it with `$PY $T ctl --dir <scratch>/up/run ...`;
  `$PY $T upgrade --dir <scratch>/up --with <layer> [start options]` then works as after `old` (it needs only `<scratch>/up/run`).
- The standard data already holds `NTH-1` to `NTH-49` and the closed `NTH-101` to `NTH-125` (`NTH-101` to `NTH-120` on the App tab,
  `NTH-121` to `NTH-125` on the Website tab; `STH-101` to `STH-112` on south). A ticket "made" with one of those identifiers is that
  ticket changed, not a new one: it stays on the tab it had (so `NTH-121` to `NTH-125` turn up under Website) and keeps what it had.
  For a new ticket take an identifier no layer uses (`NTH-300`).
- An Archive already open updates by itself at the poll's next ask after `c read '{"project":"north","kinds":["archive"]}'`.
- The seeded held presses (`NTH-7`, `STH-7`) stay held while their ticket keeps its round-2 label and none of the press shows on the
  board. Your own actions can end them: a `read` once the run's clock has moved 2 minutes past the press gives the button back ("The
  earlier press (Accept) showed no sign on the board two minutes after the service stopped waiting for it, so it can be pressed
  again"); moving the ticket out of round 2 (`ticket` with another `round`) lets a read begun 2 minutes after the press find that its
  comment did not reach the ticket (W-H15), its note back as a draft. To keep one held, keep
  clock moves under 2 minutes in all and leave its ticket where it is; for a held press of your own, use `scenario held-closed` or
  `board {"write_lost": ["update_issue"]}` before pressing.
- **A hidden tab and a screen reader, in the harness.** There is no real hidden tab: headless Chromium never hides one, so
  `opened.hide()` and `opened.show()` emulate it, setting what the document says (`visibilityState`, `hidden`) and firing
  `visibilitychange`, and say so in the page's console. The browser does not stop or slow the page's timers as a real hidden tab
  does: what is tried is what the page itself does when told it is hidden. There is no screen reader either: what one would say is
  tried from the accessibility tree Chromium builds (Playwright's `get_by_role` and accessible names), and live
  regions by their `aria-live` attribute and the text put in them. A pass that must hear the page uses a real browser and a real screen
  reader, outside the harness.
- `ticket` always takes the identifier (`NTH-5`); the board's id is `id-` and the identifier (`id-NTH-5`, as `issue_fails` wants it).
  An identifier the board does not hold is added (it needs a `round`); `"round": "closed"` puts it in the closed list (status done,
  closed at its `updatedAt`, which `set` can give), read with `read` kind `archive`.

**A builder adds data for a new item** in `tools/try/trydata.py`: one function `def w_xx(world)` that puts what the item needs on the
boards with the builders there (`waiting`, `planning`, `closed`, `put_ticket`, `pull_request`; `world.seeds` for a press made at start),
added to `LAYERS`, with identifiers no other layer uses. QA starts the run with `--with w_xx`. A control action the item needs goes in
`trycontrol.py`, with its test in one of `tests/test_try_*.py`; the item's "What to try" names both.

### Dependencies

Three chosen, each pinned with every package it brings (19 pins in all in `requirements.txt`, from `pip freeze` of a clean install;
`pip check` finds nothing broken). Everything else is the standard library. The Markdown renderer is not one of them: it is written here (below).

| What | Package | Why this one |
|---|---|---|
| Template engine | `Jinja2==3.1.6` (brings `MarkupSafe==3.0.4`, pinned with it) | Escapes every value it prints once `autoescape` is on, and its syntax is close enough to the Django templates ThankMu's view is written in that the pages are rewritten tag for tag, not redesigned |
| Production server | `waitress==3.0.2` | A threaded WSGI server in pure Python with no dependencies of its own: nothing to compile on the server, and threads suit a service whose slow work is waiting for a board to answer |
| The board chat's model (W-H5) | `anthropic==2.17.0` and what it brings: `anyio`, `annotated-types`, `docstring_parser`, `h11`, `httpcore2`, `httpx2`, `idna`, `jiter`, `opentelemetry-api`, `pydantic`, `pydantic_core`, `sniffio`, `truststore`, `typing-inspection`, `typing_extensions` | Anthropic's official Python SDK: the item asks for it, and it carries the request shape, streaming, typed errors and token counting as Anthropic documents them, rather than a hand-written client that would drift. It is imported by `qa/model_http.py` only, inside its calls: the service starts and every test runs without it (`tests/test_chat_without_sdk.py`). `pydantic_core` and `jiter` are compiled wheels: the image's `pip install` takes them from PyPI's Linux wheels for 3.12 |

**Autoescape is on for every template.** The service builds one Jinja2
`Environment`, with `autoescape=True`, and every page and block is rendered from
it. Jinja2 does not escape unless told to, and the view shows text that agents
and people wrote.

**The Markdown renderer is written here, not pinned.** Text from the board (what to try, the review, the Strategist's last
comment and a person's notes) is drawn as Markdown by `qa/markdown.py`, from the text alone and never trusted.
A library (markdown-it-py, mistune) would be a fourth pin, with its own dependencies, for a parser whose job here is the
opposite of a general one: it has to draw a small fixed set of elements and refuse everything else. Its options, and the
plugins for tables, task boxes and strikethrough, would each be a thing to get wrong (raw HTML off, link validation, image
handling), and the rules that matter most here (the address rule, links and images off for the chat, heading shift, depth and
width bounds, the fallback to escaped text) would be written on top of it anyway. So the renderer is a block parser, then an
inline parser over a flat list of items (the CommonMark delimiter-stack rules for emphasis, a bracket stack for links), then one
writer that escapes every string as it writes it: no chain of substitutions on a string, no step where text is turned into markup
and repaired. It has no recursion that input can deepen: blocks recurse to at most six levels, inline text does not recurse.

- **What the output can hold.** Tags: `p br hr h1`-`h6 strong em del code pre ul ol li blockquote table thead tbody tr th td div a
  span`. Attributes: `class` (a fixed list), `href` `target` `rel` on a link, `start` (a whole number) on `ol`,
  `role` and `aria-label` (constants) on a task box. No `style`, no event attribute, no `img`, no `input`, no `form`, no `iframe`.
  HTML in the text, comments, CDATA and entities are shown as the characters written. The one place the result is marked safe is
  the last line of `markdown.render`; a test parses every module with `ast` and every template, and fails on any other `Markup`,
  `markupsafe` import (aliased or not), `mark_safe`, `|safe` or `autoescape`.
- **Addresses** (`text.link_target`, the rule shared with the sentences the service writes): a link goes only to an `https` address
  with a plain host (no userinfo, backslash, space or control character, no non-ASCII, no quote or angle bracket) or, root-relative
  (`/x`, never `//x`), to the board. `http:` was accepted by the earlier rule and no longer is. A bare address ends at whitespace, a
  quote, an angle bracket or one of `[ ] * ~`, so text is scanned once. In `[words](address)` the address may be `<...>`, hold balanced
  parentheses, and be followed by a `"title"` or `'title'` (dropped); an empty link is drawn as its address. Entity- and percent-encoded schemes are
  never decoded, so they never match. Reference-style links and their definitions are not drawn at all, so none can carry an
  address in. A link opens in a new tab with `rel="noopener noreferrer"`. When a link's words are themselves an address that is not
  where it goes, the page adds "goes to <address>". The rule, for link words and an image's alt words alike: take the words, drop what
  draws nothing or a blank (zero-width, bidi, format, control, private, unassigned, variation selectors, U+2800, U+3164 and the like),
  fold them with NFKC (full-width letters and dots, `。` read as a dot), drop every combining mark, and read a backslash as a slash. Then
  search the result, with one linear regex and whatever characters adjoin, for host-shaped runs: dot-separated labels (letters, digits,
  hyphens) ending in 2-24 letters or starting `xn--`, an IPv4 literal, or `localhost`; `://` with no host after it counts as one. If ANY
  run's host is not the target's host (`www.` ignored; a subdomain, a suffix or a longer name is another host), "goes to" is shown.
  A false alarm (`README.md`) is only noise. The invisible characters are also not drawn in link words. An image is a link to its address (`class="qa-image"`, its alt words, or the
  word "image") and nothing loads: no `img`, no `srcset`, no CSS `url`.
- **Links and images off** (`links=False`, for the chat's answers): link and image words stay as text, the address is dropped, a
  bare address and an autolink stay as text, and no ticket identifier is linked.
- **A ticket identifier** with the project's own prefix (`ticket_prefix`), a dash and 1 to 9 digits with no leading zero (`PFX-12`;
  `PFX-012` and `PFX-0` are text), case-exact, is a link (W-J7: `ticket_links.target`, the one rule, from what the service keeps; no
  board call): to its card when the ticket is open and the page draws a section for it (a waiting round, a planning section, a team
  round, a pressed ticket's: `view.sections_of`, the page's own rule: `/?tab=<its tab>&card=<identifier>`, with the page's phase only
  when that ticket is in the phase, so a link never leads to a narrowed page that does not show it); to the Archive of its tab opened
  at it when it is closed and the kept Archive holds it (`sub=archive&shown=<enough to reach it>&open=<identifier>`; the page's phase
  kept); else to the ticket on the board in a new tab (made by `board.issue_url`): a ticket not kept, and an open ticket with no
  section (an ordinary card of the team's), at every width. A link into the view opens in the same tab; in the bubble's window it goes to the full page
  (`target="_top"`). The index is built once per page, and only when a text holds an identifier; at most 100 are links in one text
  (`ticket_links.MAX_LINKS`), the rest text. A link's target is as kept when the page was drawn: a ticket that closes later keeps its
  card link until the page is drawn again. It is a link only when what is written on each side of it is white space, the start or end of the text, a line break, a
  formatting mark that became bold or italic, or sentence punctuation (`. , ; : ! ?`) then white space or the end, or it is in a pair
  of parentheses that stands so: `PFX-1`, `(PFX-1)`, `PFX-1.`, `**PFX-1**`. Beside any other character, including a mark that splits it
  out of an address (`/~PFX-1`, `/[PFX-1]`, `<PFX-1>`), inside an address or a path (`www.x.test/PFX-1`, `mailto:PFX-1@x`), as a
  mention (`@PFX-1`), with another prefix, or inside code, it stays text. Notes are
  drawn with the board address and the prefix, exactly as comments are. The one-line summary in a section's header is plain text with
  its marks stripped (`~~x~~`, `***x***` and the rest), and no link is made in it.
- **Cut from** (W-J7): a line `Cut from <identifier>` in a ticket's description (alone on its line; white space and a full stop after
  it tolerated; in the first 20,000 characters; the board cuts a list row's description at 1,200) gives its card and its section the
  line "Cut from <identifier>", the identifier a link by the rule above. It is read from the open list's rows and kept beside the kept
  list (`open_cut_from`, as `open_unheld`), never in it, so an earlier version reads the kept list as before.
- **An identifier that is not a ticket name** (`wellformed.is_ticket_name`: the registered prefix, whatever it holds, a dash and 1 to 9 digits; W-J7, ruled
  2026-12-10) is refused where each list is read (the waiting, planning, open and closed lists) and counted with the tickets that could
  not be read: `PFX-1.2` and `PFX-1-2` would share one section key.
- **A single newline** is a line break (`markdown.SINGLE_NEWLINE_IS_BREAK`, one constant). The board's own rendering could not be
  checked from here; agents type a newline to start a new line, and a reader would notice it vanish.
- **Headings** are drawn below the section's own: `render(text, level=3)` draws `#` as `h4`, capped at `h6`.
- **Bounds:** a text over **100,000 characters** (`MAX_CHARS`, far above any real comment; a guard against a hostile or runaway
  text) is drawn in part, with a sentence that says about how much is not shown. It is cut at the last block boundary at or before the
  limit that is not inside a fence (a fence in a quote or a list item counts); when that would keep less than half of the limit, at the
  last line end outside a fence that keeps half, else at the limit, backed off to a space so no word is cut. **A page has a budget of
  1,000,000 characters** (`PAGE_BUDGET`, opened by `pages.render` for every page, kept per thread): at the measured 0.2 seconds per
  100,000 characters of hostile text that is about 2.3 seconds of drawing at the very worst. Once the texts drawn on one page add up past it,
  each further text is shown escaped and plain with a sentence. Every tab's panel is in the page, so the panel of the tab that is shown
  may spend all of the budget and the other tabs stop at half of it: what the person is looking at is the last to go plain. An
  ordinary board (200 tickets of 3,000 characters) uses 600,000 and is drawn whole. Quotes and list items nested over 6 levels, and emphasis nested over 6 levels, are shown without
  their formatting; a table over 20 columns or 300 rows is shown as written. Each says so in a sentence under the text. Address
  scanning is linear (each character is looked at a bounded number of times), and the tests check that time at twice the text is under
  2.5 times the time. Any error while drawing shows the whole text escaped, with a sentence, and is never a 500. Hostile text (10,000 `>` or
  `[`, 50,000 `*` `_` `` ` ``, huge table rows, unclosed fences, deep lists) is drawn inside a time bound by a test.
- **Parsed:** headings, bold, italic, strikethrough, lists (nested, numbered, loose or tight; an empty item does not make a list loose),
  task boxes (a text mark, never a control; the item loses its bullet), quotes (with lazy continuation lines), inline code, fenced
  code, tables (also straight after a line of text), rules, links, images and autolinks. **Not drawn:** HTML, reference links,
  indented code blocks, setext headings (`---` under a line is a rule), footnotes.
- **No folding is added by this renderer.** What folded before (the section's own fold) is unchanged, and a text is never cut for
  length except by the bounds above. Redaction has already been done by the real sides, as before. The one thing rendering shows
  that redaction could not see: a secret broken up by marks (`sec*re*t`) was never matched as one string.
- **Left plain on purpose:** the sentence at the head of a section about a press (`acts.said`) is written by the service and only
  has its bare addresses made links (`text.addresses`); the text in a note's edit box is the text as typed.

Deliberately not dependencies:

- **No HTTP client of the service's own.** ThankMu's view uses `httpx`. Every outside call here goes
  through one of five interfaces. The real side of four of them is `urllib` from the standard library; the fifth, the chat's model,
  is the Anthropic SDK, which brings its own (`httpx2`), used by that real side alone.
- **No password library.** `hashlib.scrypt` with a salt per user, compared with
  `hmac.compare_digest`.
- **No database driver or ORM.** `sqlite3`.
- **No test runner.** `python3 -m unittest discover -s qa_service/tests`.

### Layout

What the service decides is kept apart from what it
touches. A module in the first group makes no request, opens no file and reads
no clock; it is given what it needs and answers with a value.

```
qa_service/
  README.md
  Dockerfile                the image
  .dockerignore             what the build leaves out
  requirements.txt          the pins above
  bin/qa-service            the command: serve, user
  bin/qa-healthcheck        the container's health check
  examples/                 the run command, a registration, a secrets file and a front-door block, placeholders only
  qa/
    --- decides; no side effects ---
    answer.py               Answer (a value, or one sentence why there is none) and Deadline (given its clock)
    comments.py             the first lines of the ticket contract, the bodies the view posts, and the reading of a ticket's comments
    times.py                board timestamps as epoch seconds
    waiting.py              section 3: tickets waiting, round, what to try, the review, wait age, the summary
    pressed.py              where a pressed ticket is (queued, running, not known, nobody on it) and which pressed sections stand
    redact.py               what a host said, with every secret of the project taken out
    accepted.py             the accepted tickets waiting for a release, per board project
    pulls.py                which pull requests belong to a ticket, and what its section draws of them
    statuses.py             what is running in one environment of one app: asked, posted, not answering
    statuspage.py           the status page, assembled from the above
    settings_rules.py       what a settings change would make of the two files; the table of secret kinds; the last-presser rule
    settings_page.py        the settings page as plain data: flags and words for each secret, never a value
    switches.py             the one list of feature switches and is_on, the one call a feature asks
    chat.py                 the board chat: the conversation checked, the identifiers it names, the request built from a whitelist, the limits and sentences
    planning.py             section 6: New Ticket and the planning tickets
    presses.py              what each press sends and changes; what makes a press refusable
    runs.py                 a run as kept: Run, Suite, Case and the rows the store returns
    harness.py              the run format and its caps: checking a posted run; the words for the latest run for a commit
    text.py                 which addresses may be a link: https, or root-relative to the board; nothing else
    wellformed.py           text from outside made well-formed, and which identifiers an address may be built from
    markdown.py             text from the board drawn as Markdown, escaped as it is written (the one place text becomes markup)
    view.py                 the sections of a page, assembled from the above
    tabs.py                 the view's tabs: ids by board project, the default tab, the address of a tab
    archive.py              the Archive (W-H11): the closed tickets checked and sorted, paging, a rundown's text, when the list is due
    lanes.py                the lanes' tickets (W-J4): what is kept of the open list and the goals, a ticket's lane, its time there
    agent_names.py          the framework's agents by name (the refactor developer, the Lead, the Strategist, the builders): the one place
    archive_page.py         the Archive's part of the view, assembled from what is kept

    --- touches; one interface each, with a fake ---
    board.py                interface Board         real: board_http.py     fake: fakes/board.py
    githost.py              interface GitHost       real: githost_http.py   fake: fakes/githost.py
    appsite.py              interface AppSite       real: appsite_http.py   fake: fakes/appsite.py
                            (one read, status(app, environment), and the parser of the status shape)
    webhook.py              interface Webhook       real: webhook_http.py   fake: fakes/webhook.py
    model.py                interface Model         real: model_http.py     fake: fakes/model.py
                            (the board chat's: stream(request) as pieces, try_key(); the model id, the address, the effort, the answer length)
                            (the body and the signature are decided here: one signed POST, ask(ask, now))
    transport.py            the one place a connection is opened (urllib, no redirect followed, http and https
                            only); Reply, and the real sides use it
    services.py             the board, app site, git host, webhook, a budget clock and "run behind a page", handed to the app whole
    fakes/                  the fakes: board, appsite, githost, webhook, transport, services

    --- the service's own ---
    errors.py               ConfigError: the one refusal that stops the service from starting
    config.py               the settings; a missing one stops the service by name
    registry.py             a project's registration and its secrets file; host name -> project;
                            refuses a secrets or data directory another user can read
    settings_try.py         tries a new board key, git token, status address or chat key through the interfaces before it is kept
    chat_flow.py            the board chat's touching side: the tickets read from the project's board (kept briefly), open answers, the stream
    refresh.py              reads a project's board behind an open page and writes the last list;
                            the only place the reads go out side by side
    fresh.py                the open view keeps itself current (W-H7): its periods, the version, the prints
    store.py                SQLite, one file per project: every read and write, and the rules
    signin.py               users, the password hash, the lockout, sessions
    wsgi.py                 host routing, the routes, the origin and token check, the frame policy
    web.py                  Request and Response, the session cookie, form parsing
    pages.py                the one Jinja2 Environment (autoescape on)
    cli.py                  serve, and user (the password comes from standard input)
    handlers/               one module per address: healthz, signin, view, notes, presses,
                            harness, api, static, settings, switches; section.py is what notes and presses share
    templates/              Jinja2 pages and the blocks a press redraws; _board.html is the view's board part, which
                            /view/board also draws alone
    static/bubble.js        the bubble and the overlay, served at /bubble.js
    static/view.js          inside the view: a press redraws its own block; the frame messages; the view keeping itself current
    static/chat.js          the board chat's panel: posts a question, reads the answer as it streams
  tools/try/                the try harness (How to try it): tryrun.py (start, ctl, restart, stop), tryserve.py (the run's
                            process), trydata.py (the projects and the data builders), tryboard.py (the stand-in board and its
                            transport), trysources.py (the other sources' transports), trycontrol.py (the control's actions),
                            tryfront.py (the TLS front), trybrowser.py (Playwright)
  tests/
```

What each interface is for, and the whole of what it may ask:

| Interface | Reaches | May ask |
|---|---|---|
| `Board` | One company on a project's Paperclip board, with that project's key | The labels, the agents and the projects, each by name; the tickets carrying a label (the planning tickets are the ones carrying `fdr_question`, filtered here by project, assignee and status); the tickets in one status (`done`); the tickets accepted since a given time (the release comment); one ticket (`GET issues/<id>`); a ticket's comments; the board's runs, once, when a ticket has been pressed; add a comment (`POST issues/<id>/comments`, `{body}`); one update of a ticket (`PATCH issues/<id>`, `{comment, labelIds, assigneeAgentId?, status?}`); create one ticket (`POST companies/<c>/issues`, `{title, description, assigneeAgentId, projectId, parentId: null, status: "todo"}`) |
| `GitHost` | One repo, with its read-only token | How many commits one commit is ahead of another (`commits_ahead`); whether the token reads the repo at all (`reads_repo`, used to try a new token); later, the head of `main` and the tags. Nothing that writes |
| `AppSite` | One repo's status address per environment, with the app token | `status(app, environment)`: one GET of `dev_status_url` or `prod_status_url` |
| `Webhook` | A project's registered harness or release address | One signed POST |
| `Model` | Anthropic's API (`model.API_ADDRESS`, fixed in code), with the project's chat key | `stream(request)`: one streamed `POST /v1/messages`; `try_key()`: one `POST /v1/messages/count_tokens` |

A test builds the service with the fakes and a store on a temporary file.
`tests/test_two_projects*.py` register two projects with different boards, repos, release tabs and secrets in one process and run every flow on both; `tests/test_no_project_knowledge.py` fails when the service's code, templates or image name a project, its domain or its ticket prefix.
No test opens a connection.

### History: what carries over from ThankMu's view

Read from ThankMu's `origin/main` at `5e4a882` (`src/thankmu/qa`, 11,522 lines,
and its tests, 10,144 lines counting their helpers). **Ported** means the module's logic is carried
over with the changes named. **Rewritten** means the behaviour is kept and the
code is new, because the old code depends on Django or on state this service
keeps differently. **Dropped** means the service has no such part.

No ThankMu file is in this repo. A ported module is brought in by the W-item
that builds its part.

| ThankMu module | Lines | Mark | Reason |
|---|---|---|---|
| `board.py` | 673 | Ported | No Django in it. Kept: a fixed list of things the board may be asked, an update built field by field so a caller cannot set a fifth, every call answering a value or one sentence, the key only ever in a header. Changed: the key is the project's own and never a person's operator key; every list is scoped to the project's company and ticket prefix; the transport is `urllib`; two reads are added (agents by name, a project's open tickets) for the refusal of a press the board is not ready for and for planning tickets |
| `waiting.py` | 718 | Ported | The parsing is plain Python: the round from the label, the latest `## What to try`, the summary, the wait age, oldest first, a ticket listed twice shown once. Changed: label ids and project names are kept in the project's SQLite file with the last list, not in the process; the three waves of reads on open become one read behind a page drawn from the last list; flags come from the app's status, not from an import; the second round's `## Review` comment is read, which ThankMu never did; the clock is passed in, never read (`datetime.now`, `date.today`); time parsing that leans on Python 3.11 is written for 3.9 |
| `reading.py` | 1,329 | Dropped | It is the checklist shape: the window of commits since the last release, marks on commits, merge requests. The board shape reads nothing from the git host on open |
| `sending.py` | 605 | Ported | About a quarter of it, the part written for the board shape. Kept: the bodies a press and a notes comment are built from, his words quoted line by line, who pressed and the deployed commit at the end. Changed: the notes comment's first line is `QA notes`; "Anything else" becomes the `New ticket` description; the two planning presses are added. The rest (fingerprints, cards, one press over the whole checklist) belongs to the checklist shape and is dropped |
| `store.py` | 196 | Rewritten | It is Django ORM calls. The rules are kept exactly: a sent note cannot be edited or deleted; one press per ticket per round, decided by a unique constraint; a press whose comment never reached the board is taken back. New: a draft belongs to the user who wrote it, where ThankMu shows every presser all drafts |
| `models.py` | 186 | Rewritten | Three Django models on Postgres become a SQLite schema, one file per project, and grow: harness runs, an approval's state as the release job reports it, the last list read from the board, sessions |
| `grammar.py` | 743 | Dropped | It reads and writes `qa:` comments on commits. The service writes nothing on a commit. `next_version` and the version pattern are carried into `release.py` |
| `signin.py` | 126 | Rewritten | It is glue over Django's `authenticate` and the app's own accounts and rate limits. The service has its own users per host, its own hash and its own lockout |
| `cache.py` | 125 | Dropped | It keeps commit comments in the process for the checklist shape. The service's memory is the last list, in SQLite, which outlives a restart |
| `history.py` | 272 | Dropped | Which checklist items show and which marks count: checklist shape only |
| `repos.py` | 204 | Rewritten | The list of repos in code, a token per repo from the environment and three ways to find the deployed commit become the `repos` of a registration file and one way: the app's status address (`dev_status_url`, `prod_status_url`) |
| `release.py` | 490 | Rewritten | Its decision is made from comments on the commit and is shared with ThankMu's release job. Here the approval and the harness result are the service's own records, and the job checks them by calling back. Kept in spirit: one module with no I/O that says what is unsettled and what the next version is Superseded by the Release Manager's own table at the end of this part. |
| `manager.py` | 781 | Rewritten | Kept: a tab is a declaration and never a template, a tab with nothing to press shows no button, what a press would ship is said in the founder's three kinds. Changed: the tabs come from a project's `releases` and not from a list in code; where a release has got to is what the job reported, not a read of GitLab pipelines Superseded by the Release Manager's own table at the end of this part. |
| `views.py` | 1,595 | Rewritten | Django views, decorators, sessions and URL reversing. Kept as behaviour: a press redraws its own block and shows its result there; a post answers with a redirect where script does not run; a refused press is a sentence and never a login page; nothing is cached. The older checklist section and its two posts (`qa_mark`, `qa_send`) are dropped |
| `manager_views.py` | 988 | Rewritten | The same, for the Release Manager. Approve no longer writes a comment on a commit: it records the approval and calls the tab's webhook Superseded by the Release Manager's own table at the end of this part. |
| `templates/qa/*.html` | 1,426 | Rewritten | Django template syntax to Jinja2, tag for tag; the wording and the markup are the reference. Changed: sections in the guide's order (ThankMu's is Tested, Waiting, Anything else, Flags, Release); `{% url %}`, `{% csrf_token %}` and `{% static %}` have no counterpart and are replaced by the service's own; colours and type come from the project's `look` |
| `templatetags/qa_text.py` | 183 | Ported | Two filters that make an address or a Markdown link in shown text pressable. Regular expressions and escaping; Django's `format_html` becomes `markupsafe` |
| `checklist.py` | 144 | Dropped | `qa/checklist.yaml`: checklist shape only |
| `gitlab.py` | 632 | Dropped | Commit comments, files at a commit, merge requests and pipelines are not read here. Two things in it are carried: `Answer` and `Deadline` (to `answer.py`) and the idea of one transport a test replaces (to `transport.py`). `GitHost` is new and small |
| `tests/test_qa_*.py` and helpers | 10,144 | Rewritten | They are pytest cases against Django's test client and database. Their names are a list of cases worth having; the service's tests are `unittest` against the four fakes |

Two modules the view depends on are outside what was read: `thankmu.web.qa_bubble`
and `thankmu.web.qa_inplace` (the bubble, and the script that redraws a block in
place). The bubble and the in-place script are written from the specification.

#### Not carried over

The known faults of ThankMu's view, none of which the service repeats:

- Three waves of board reads on open (12 seconds cold).
- Project names remembered per process.
- Requests signed with a person's operator key.
- Tickets listed for the whole company, not scoped to the project.
- Accept handing the ticket to the refactor developer; it goes to the Lead.
- The notes comment not starting `QA notes`.
- No New Ticket section.
- The checklist and the commit comments of the first version.

### History: what carries over from ThankMu's Release Manager

Read from the reference copy of ThankMu's `src/thankmu/qa`: `manager.py`, `manager_views.py`, `release.py`, `gitlab.py` (for the git host's API shapes only) and the two templates.
ThankMu's console wrote an approval comment on a commit for a project-side job to act on; this service cuts the tag itself, so the decisions and the wording are carried and that mechanism is not.

| ThankMu module | Mark | What carried, what did not |
|---|---|---|
| `release.py` (the decision) | Rewritten | Carried: one module with no I/O that decides; the checks (the commit is on the branch, the version is not taken, the commit carries no release tag already, what is unsettled is three things and a waiting ticket is not one); the next version; the sentence for each refusal. Not carried: every check about a comment (its author, the bot user, a harness result posted after it, overrides named in it): the approval is the service's own record, so there is no comment to forge or to go stale. The decision now answers the exact tag to create |
| `manager.py` (the tab) | Rewritten | Carried: a tab is a declaration and never a template; what is live comes from the target's own status and never from a tag; where the release is is read from the host and not remembered as a guess; what a press would ship, in the stakeholder's kinds. Not carried: the tab list in code (it is `releases` in the registration), the unbuilt tabs, the two ways of reading production (there is one: the status call), the window of commits read to name tickets (tickets come from the board by the status page's accepted rule) |
| `manager_views.py` (the console) | Rewritten | Carried: the press redraws with its sentence, a confirmation that lists exactly what is unsettled, a tab with nothing to press shows no button, the pipeline's words. Not carried: Django views, the approval comment on a commit, the project-side job: the press creates the tag with the release token |
| `gitlab.py` | Ported (shapes only) | Carried: the tags read, the branches that hold a commit, the pipelines of a ref, `PRIVATE-TOKEN`, one `Answer` for everything. Not carried: commit comments, files at a commit, merge requests, its transport and its single write (a commit comment). The write is now creating a tag |
| `templates/qa/manager.html`, `_target_tab.html` | Rewritten | Carried: the wording ("what production is running", "ships switched off", "goes out live"), the order of a tab. Not carried: Django syntax, the unbuilt tabs, the per-target template fields (a tab's difference is `flags` and `tag_form`) |

Not carried over: ThankMu's history notes, names, addresses and ticket numbers; and an ordering between releases ("must release before"): no key for it was specified, so a tab does not warn about one.
