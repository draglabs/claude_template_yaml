BEGIN TRANSACTION;
CREATE TABLE accepted_list (
    id        integer primary key check (id = 1),
    read_at   real,               -- when the list in `body` was read
    body      text,               -- the accepted tickets as JSON (a list of waiting.Accepted)
    problem   text not null default '',
    tried_at  real
);
CREATE TABLE app_status (
    app       text not null,
    environment text not null,
    source    text not null check (source in ('asked', 'posted')),
    body      text,               -- the last good status as JSON (appsite.Status); null while none has been
    at        real,               -- when it was answered or posted
    problem   text not null default '',   -- asked only: why the latest ask failed; empty after a good one
    tried_at  real,               -- asked only: when the latest ask was made
    primary key (app, environment, source)
);
CREATE TABLE archive_list (
    id        integer primary key check (id = 1),
    read_at   real,               -- when the list in `body` was read; null while none has been
    body      text,               -- archive.Kept as JSON
    problem   text not null default '',
    tried_at  real,
    asked_at  real                -- when a read was asked for whatever the list's age (a note was sent from it); null: never
);
CREATE TABLE archive_rundowns (
    ticket     text primary key,  -- the board's id of the ticket
    asked_at   real,              -- when it was last opened with nothing good kept: a read is wanted when this is after tried_at
    updated_at text not null default '',  -- the row's updatedAt the text was read for
    read_at    real,              -- when the text was read; null while none has been
    text       text,              -- the rundown, redacted and cut; '' when the ticket had none
    problem    text not null default '',
    tried_at   real
);
CREATE TABLE archive_sent (
    ticket     text not null,
    closed     text not null,     -- the completedAt (else updatedAt) of the closing the note was sent on, as the list had it
    username   text not null,
    at         real not null,
    primary key (ticket, closed)
);
CREATE TABLE board_list (
    id        integer primary key check (id = 1),
    read_at   real,               -- when the list in `body` was read; null while none has been
    body      text,               -- the last list as JSON (waiting.Snapshot)
    problem   text not null default '',   -- why the latest try failed; empty after a good read
    tried_at  real
);
CREATE TABLE board_runs (
    id        integer primary key check (id = 1),
    read_at   real,               -- when the read of the runs began; null while none has been
    body      text,               -- pressed.RunsRead as JSON
    problem   text not null default '',
    tried_at  real
);
CREATE TABLE chat_settings (
    id            integer primary key check (id = 1),
    daily_ceiling integer not null
);
CREATE TABLE chat_usage (
    id            integer primary key,
    at            real not null,
    day           text not null,              -- the UTC day it counts against the ceiling, YYYY-MM-DD
    username      text not null,
    ending        text not null default 'open',   -- model.ENDINGS, or 'open' while the answer is coming
    input_tokens  integer not null default 0,
    output_tokens integer not null default 0,
    cache_read    integer not null default 0,
    cache_write   integer not null default 0
);
CREATE TABLE drafts (
    id        integer primary key autoincrement,
    username  text not null,      -- a draft is its writer's alone
    ticket    text not null,      -- the board's id of the ticket; empty for the New Ticket box
    round     text not null,      -- 1, 2, planning, or new
    body      text not null,
    created   real not null,
    claim     text not null default '',   -- the request that is sending it now; empty when none is
    held      integer not null default 0, -- 1: it may already have been sent, so it is not sent again unless he says so
    identifier text not null default '',  -- the ticket's identifier when it was written, to name the ticket once no list holds it
    verified  integer not null default 1  -- 0: written for a ticket no list held, so the identifier is the form's and unconfirmed
);
CREATE TABLE failures (
    username     text primary key,
    count        integer not null,
    last_failure real,
    locked_until real
);
CREATE TABLE feature_switches (
    name      text primary key,   -- a name on qa/switches.py's list; one no longer on it is deleted at open
    state     integer not null check (state in (0, 1))
);
CREATE TABLE git_ahead (
    app       text primary key,
    live      text not null,      -- the commits the count was read for
    dev       text not null,
    count     integer,            -- commits dev is ahead of live; null while none has been read for these commits
    capped    integer not null default 0,
    read_at   real,
    problem   text not null default '',
    tried_at  real
);
CREATE TABLE harness_asks (
    app       text primary key,
    at        real not null       -- when "Run it again" last called the webhook for this app
);
CREATE TABLE harness_cases (
    id        integer primary key autoincrement,
    run       integer not null,
    suite     integer not null,
    position  integer not null,
    title     text not null,
    result    text not null check (result in ('passed', 'failed', 'skipped')),
    reason    text not null default ''
);
CREATE TABLE harness_runs (
    id        integer primary key autoincrement,   -- arrival order: a later post has a larger id
    app       text not null,
    commit_sha text not null,
    run_url   text not null,       -- kept as text, shown as a link, never fetched
    started   real not null,
    seconds   real not null,
    arrived   real not null,
    passed    integer not null,
    failed    integer not null,
    skipped   integer not null
);
CREATE TABLE harness_suites (
    id        integer primary key autoincrement,
    run       integer not null,
    position  integer not null,
    title     text not null
);
CREATE TABLE posted_notes (
    ticket    text not null,
    round     text not null,
    text      text not null,      -- what Notify the team posted, so it can be shown before the board is read again
    at        real not null
);
CREATE TABLE presses (
    id        integer primary key autoincrement,
    ticket    text not null,
    round     text not null,
    since     real not null,      -- when the ticket began waiting, as read when it was pressed (the section shows its press by it)
    kind      text not null,
    username  text not null,
    pressed_at real not null,
    commit_sha text not null,     -- the deployed commit; empty when it was not known
    answer    text not null default '',   -- what the board answered
    state     text not null default 'inflight' check (state in ('inflight', 'done', 'unconfirmed', 'superseded')),
    draft_ids text not null default '[]', -- the drafts the press carried
    identifier text not null default '',  -- the ticket's head as it was pressed: what its section is drawn from once the
    title     text not null default '',   -- ticket has left the labelled lists
    project   text not null default '',
    summary   text not null default '',
    project_id text not null default '',  -- the board project's id, which says which tab its section stays in
    gave_up_at real,                      -- when the service stopped waiting for the update (a held press); null otherwise
    given_back_at real,                   -- when a held press was given back (the button came back); a row so kept is history
    closing   text not null default '',   -- the "By" and commit lines the press's comment ends with, which is how it is known on the board
    seen_ids  text not null default '',   -- JSON list of the ids of the ticket's comments when the press began; '' when they could not be read
    comment_seen_at real,                 -- when the press's own comment was first seen on the ticket; null until then
    told      integer not null default 0, -- 1: the page that was showing the hold has been told how it ended
    read_at   real,                       -- when a read of the ticket for this held press was last made (bounds the asking)
    finishes  text not null default '[]', -- JSON list of the finishes of this press: {at, by, answer}
    rest_at   real,                       -- when the rest of it (the label change, the hand-over) was known applied: a finish the
                                          -- board answered, or a read that found the label gone; null until then
    unsent_at real,                       -- W-H15: when a held press's comment was found not to have reached the ticket (the label gone
                                          -- and its own comment not on it: the notes it carried were given back); null otherwise
    waits_on  text                        -- W-J1, a Start only: JSON list of the open blockers its fresh read named ([]: it wrote in_progress,
                                          -- else it wrote no status); null for every other press (presses.start_waits)
);
INSERT INTO "presses" VALUES(1,'id-landed','2',1799996400.0,'accept','alice',1800000000.0,'abc123','{"id": "id-landed", "status": "in_progress"}','done','[]','ID-LANDED','T id-landed','App','S','p1',NULL,NULL,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(2,'id-start','start',1799996400.0,'start','alice',1800000000.0,'abc123','{"id": "id-start", "status": "in_progress"}','done','[]','ID-START','T id-start','App','S','p1',NULL,NULL,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,'[]');
INSERT INTO "presses" VALUES(3,'id-start-waits','start',1799996400.0,'start','alice',1800000000.0,'abc123','{"id": "id-start-waits", "status": "in_progress"}','done','[]','ID-START-WAITS','T id-start-waits','App','S','p1',NULL,NULL,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,'["ACM-62"]');
INSERT INTO "presses" VALUES(4,'id-inflight','2',1799996400.0,'accept','alice',1800000000.0,'abc123','','inflight','[]','ID-INFLIGHT','T id-inflight','App','S','p1',NULL,NULL,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(5,'id-held','2',1799996400.0,'accept','alice',1800000000.0,'abc123','the update: no answer after 30 s; the re-read: the ticket still carried fdr_qa_2','unconfirmed','[]','ID-HELD','T id-held','App','S','p1',1800000030.0,NULL,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(6,'id-given-back','2',1799996400.0,'accept','alice',1800000000.0,'abc123','the update: no answer after 30 s','superseded','[]','ID-GIVEN-BACK','T id-given-back','App','S','p1',1800000030.0,1800000200.0,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(7,'id-comment','2',1799996400.0,'accept','alice',1800000000.0,'abc123','the update: no answer after 30 s; settled by a read: the press''s own comment was on the ticket','done','[]','ID-COMMENT','T id-comment','App','S','p1',1800000030.0,NULL,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(8,'id-note-kept','2',1799996400.0,'accept','alice',1800000000.0,'abc123','the update: no answer after 30 s; settled by a read: the press''s own comment was on the ticket; a note that went with it is not in its comment, and is kept as a draft','done','[1]','ID-NOTE-KEPT','T id-note-kept','App','S','p1',1800000030.0,NULL,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(9,'id-label-gone','2',1799996400.0,'accept','alice',1800000000.0,'abc123','the update: no answer after 30 s; settled by a read: the ticket no longer carried the label','done','[]','ID-LABEL-GONE','T id-label-gone','App','S','p1',1800000030.0,NULL,'','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(10,'id-blind','2',1799996400.0,'accept','alice',1800000000.0,'abc123','the update: no answer after 30 s; settled by a read: the ticket no longer carried the label, and the press''s comment could not be looked for, so its notes are kept as may have been sent','done','[2]','ID-BLIND','T id-blind','App','S','p1',1800000030.0,NULL,'','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(11,'id-not-reached','2',1799996400.0,'accept','alice',1800000000.0,'abc123','the update: no answer after 30 s; settled by a read: the ticket no longer carried the label and the press''s own comment was not on it','superseded','[3]','ID-NOT-REACHED','T id-not-reached','App','S','p1',1800000030.0,1800000200.0,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,1800000200.0,NULL);
INSERT INTO "presses" VALUES(12,'id-landed-itself','2',1799996400.0,'accept','alice',1800000000.0,'abc123','the update: no answer after 30 s; settled by a read: the ticket no longer carried the label and the press''s own comment was not on it; the ticket stood as the press sets it','done','[4]','ID-LANDED-ITSELF','T id-landed-itself','App','S','p1',1800000030.0,1800000200.0,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,1800000200.0,NULL);
INSERT INTO "presses" VALUES(13,'id-lists-only','2',1799996400.0,'accept','alice',1800000000.0,'abc123','the update: no answer after 30 s; settled by a read: the ticket no longer carried the label and the press''s own comment was not on it; the ticket itself was not in hand to see how it stood','superseded','[]','ID-LISTS-ONLY','T id-lists-only','App','S','p1',1800000030.0,1800000200.0,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,1800000200.0,NULL);
INSERT INTO "presses" VALUES(14,'id-start-itself','start',1799996400.0,'start','alice',1800000000.0,'abc123','the update: no answer after 30 s; settled by a read: the ticket no longer carried the label and the press''s own comment was not on it; the ticket stood as the press sets it','done','[]','ID-START-ITSELF','T id-start-itself','App','S','p1',1800000030.0,1800000200.0,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,1800000200.0,NULL);
INSERT INTO "presses" VALUES(15,'id-upgraded','2',1799996400.0,'accept','alice',1800000000.0,'abc123','the update: no answer after 30 s; settled by a read: the ticket no longer carried the label and the press''s own comment was not on it; the ticket itself was not in hand to see how it stood; a later read: the ticket stood as the press sets it','done','[]','ID-UPGRADED','T id-upgraded','App','S','p1',1800000030.0,1800000200.0,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,1800000200.0,NULL);
INSERT INTO "presses" VALUES(16,'id-late','2',1799996400.0,'accept','alice',1800000000.0,'abc123','settled by a read: the press''s own comment was on the ticket after the button had come back, so it landed late','done','[]','ID-LATE','T id-late','App','S','p1',1800000030.0,1800000200.0,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(17,'id-late-kept','2',1799996400.0,'accept','alice',1800000000.0,'abc123','settled by a read: the press''s own comment was on the ticket after the button had come back, so it landed late; a note that went with it is not in its comment, and is kept as a draft','done','[5]','ID-LATE-KEPT','T id-late-kept','App','S','p1',1800000030.0,1800000200.0,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(18,'id-reached-after','2',1799996400.0,'accept','alice',1800000000.0,'abc123','the update: no answer after 30 s; settled by a read: the ticket no longer carried the label and the press''s own comment was not on it','superseded','[]','ID-REACHED-AFTER','T id-reached-after','App','S','p1',1800000030.0,1800000200.0,'By: alice
Deployed commit: abc123','[]',1800000400.0,0,NULL,'[]',NULL,1800000200.0,NULL);
INSERT INTO "presses" VALUES(19,'id-crash','2',1799996400.0,'accept','alice',1800000000.0,'abc123','settled by a read: the press''s own comment was on the ticket','done','[]','ID-CRASH','T id-crash','App','S','p1',NULL,NULL,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(20,'id-came-back','2',1799996400.0,'accept','alice',1800000000.0,'abc123','{"id": "id-came-back"}','superseded','[]','ID-CAME-BACK','T id-came-back','App','S','p1',NULL,NULL,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(21,'id-unmatched','2',1799996400.0,'accept','alice',1800000000.0,'abc123','settled by a read','done','[]','ID-UNMATCHED','T id-unmatched','App','S','p1',1800000030.0,NULL,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(22,'id-cut','2',1799996400.0,'accept','alice',1800000000.0,'abc123','{"id": "id-cut", "description": "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx','done','[]','ID-CUT','T id-cut','App','S','p1',NULL,NULL,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(23,'id-whole','2',1799996400.0,'accept','alice',1800000000.0,'abc123','{"id": "id-whole", "companyId": "company-1", "projectId": "p1", "goalId": null, "parentId": null, "identifier": "ID-WHOLE", "title": "T id-whole", "description": "## What\n\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the tick','done','[]','ID-WHOLE','T id-whole','App','S','p1',NULL,NULL,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(24,'id-whole-came-back','2',1799996400.0,'accept','alice',1800000000.0,'abc123','{"id": "id-whole-came-back", "companyId": "company-1", "projectId": "p1", "goalId": null, "parentId": null, "identifier": "ID-WHOLE-CAME-BACK", "title": "T id-whole-came-back", "description": "## What\n\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s description.\nA made-up line of the ticket''s descriptio','superseded','[]','ID-WHOLE-CAME-BACK','T id-whole-came-back','App','S','p1',NULL,NULL,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(25,'id-lost-qa-1','1',1799996400.0,'complete','alice',1800000000.0,'abc123','the board''s answer was lost; the ticket no longer carried fdr_qa_1','done','[]','ID-LOST-QA-1','T id-lost-qa-1','App','S','p1',NULL,NULL,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(26,'id-lost-qa-2','2',1799996400.0,'accept','alice',1800000000.0,'abc123','the board''s answer was lost; the ticket no longer carried fdr_qa_2','done','[]','ID-LOST-QA-2','T id-lost-qa-2','App','S','p1',NULL,NULL,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
INSERT INTO "presses" VALUES(27,'id-lost-question','planning',1799996400.0,'write','alice',1800000000.0,'abc123','the board''s answer was lost; the ticket no longer carried fdr_question','done','[]','ID-LOST-QUESTION','T id-lost-question','App','S','p1',NULL,NULL,'By: alice
Deployed commit: abc123','[]',NULL,0,NULL,'[]',NULL,NULL,NULL);
CREATE TABLE release_approvals (
    id        integer primary key autoincrement,
    tab       text not null,
    username  text not null,
    approved_at real not null,
    commit_sha text not null,
    version   text not null,
    tag_name  text not null,
    comment   text not null,
    unsettled text not null default '[]',    -- the names unsettled when it was pressed
    overridden text not null default '[]',   -- and which of those he pressed through
    state     text not null check (state in ('approved', 'sending', 'tagged', 'deploying', 'live', 'failed', 'unconfirmed', 'refused', 'not_known', 'asked')),
    reason    text not null default '',
    pipeline_url text not null default '',
    tagged_at real,
    updated_at real not null,
    given_up_at real                         -- when a presser's check gave this release up; null for every other row, and for rows made before this column
);
CREATE TABLE release_facts (
    tab       text primary key,
    read_at   real,
    body      text,               -- what the git host said about the tab, as JSON (release_read.Facts)
    problem   text not null default '',
    tried_at  real
);
CREATE TABLE repo_pulls (
    repo      text primary key,
    body      text,               -- the last good list as JSON (pulls.to_json); null while none has been read
    read_at   real,
    problem   text not null default '',   -- why the latest try failed; empty after a good read
    tried_at  real
);
CREATE TABLE results (
    session_hash text not null,   -- the session the sentence is for
    key       text not null,      -- the section it is shown in
    sentence  text not null,
    at        real not null,
    primary key (session_hash, key)
);
CREATE TABLE sessions (
    token_hash text primary key,
    host       text not null,
    username   text not null,
    fingerprint text not null,    -- of the password hash it was issued under; a new password ends it
    csrf       text not null,
    created    real not null,
    expires    real not null
);
CREATE TABLE settings_changes (
    id        integer primary key autoincrement,
    at        real not null,
    username  text not null,
    what      text not null,      -- the value's name ("board key", "presser added: dana"), never the value
    secret    text                -- the secret's name when the change set one: its last row says when and who
);
CREATE TABLE stays (
    id        integer primary key autoincrement,
    ticket    text not null,      -- the board's id of the ticket
    label     text not null,      -- fdr_qa_1, fdr_qa_2 or fdr_question
    began_at  real not null,      -- the first sighting (the service's clock): the stay's identity, a press's `since`
    blocked   real,               -- the row's blockedTransitionAt when the stay was first seen; null when it had none
    ended_at  real,               -- when it was seen without the label; null while it lasts
    updated   real                -- the row's updatedAt at the first sighting, for the waiting time shown; null when it had none or
                                  -- the stay was opened before W-H12 (it is then shown from the first sighting)
);
CREATE TABLE stays_to_adopt (
    label     text primary key
);
CREATE TABLE ticket_branches (
    ticket    text primary key,   -- the board's id of the ticket
    branch    text,               -- the branch the board holds for it ('' when it holds none); null while never read
    branch_cut integer not null default 0,   -- 1: redaction or the cut changed it, so it is never compared for equality
    read_at   real,
    problem   text not null default '',
    tried_at  real
);
CREATE TABLE ticket_comments (
    ticket     text primary key,  -- the board's id of the ticket
    updated_at text not null default '',  -- the row's updatedAt when they were read
    read_at    real not null,
    newest     integer not null,  -- how many were asked for
    body       text,              -- the comments as JSON; null when the read failed
    problem    text not null default ''
);
CREATE INDEX drafts_by_writer on drafts (username, ticket, round);
CREATE UNIQUE INDEX presses_live on presses (ticket, round) where state != 'superseded';
CREATE INDEX harness_runs_by_commit on harness_runs (app, commit_sha);
CREATE INDEX harness_suites_by_run on harness_suites (run);
CREATE INDEX harness_cases_by_run on harness_cases (run);
CREATE UNIQUE INDEX release_in_flight on release_approvals (tab)
    where state in ('approved', 'sending', 'tagged', 'deploying', 'unconfirmed');
CREATE UNIQUE INDEX stays_open on stays (ticket, label) where ended_at is null;
CREATE INDEX stays_by_ticket on stays (ticket, label, began_at);
CREATE INDEX chat_usage_day on chat_usage (day);
DELETE FROM "sqlite_sequence";
COMMIT;
