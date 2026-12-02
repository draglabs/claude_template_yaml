# FWADR-046: Claude Code hooks tell the VS Code Terminal Relay what each session is doing

**Status:** accepted; installed in the template, not yet seen working with a live session
**Date:** 2026-12-02
**Deciders:** user (framework author) + Template Developer
**Piloted in:** the template repo, on the user's machine.

## Context

The user runs many Claude Code sessions in VS Code terminals. His VS Code Terminal Relay
(extension `davidstrom.vscode-terminal-relay`) lets an assistant read and drive those
terminals, but it cannot read a Claude Code screen: Claude is a full-screen program, so
its output is not a stream of command output. Claude Code's own hooks can report what a
session is doing. The user: "Hook., plus experimental feature… `claude_template_yaml`
that is my proven development framework so it will handle installing the hook into the
template, and then subsequently detecting if it needs to be on based on if the relay is
activated." The relay's side (its endpoints, how it maps a session to a terminal) was
specified by the relay's own assistant and is not the framework's.

## Decision

1. **The framework ships the hook script,** `.claude/hooks/relay-hook.sh`. On each event
   it posts the hook's JSON, unchanged, to the relay on `127.0.0.1`, with the script's
   ancestor process ids so the relay can tell which terminal the session is in. It rides
   the session-start sync like every other hook, so every project has the file.
2. **Five events:** `SessionStart`, `UserPromptSubmit`, `Stop`, `SessionEnd`, and
   `Notification` matched to `permission_prompt|idle_prompt`. Tool-call events are left
   out: they fire on every tool call and the relay does not use them.
3. **The framework turns it on only where the relay runs.** At session start,
   `.claude/hooks/relay-install.sh` checks that `~/.vscode-terminal-relay/info.json` and
   `token` are readable, that the process `info.json` names is alive, and that the
   relay's `/health` says `"hooks":true`. If so it merges
   the five entries into the project's `.claude/settings.local.json`. That file is per
   machine and never committed, so the hooks never reach a machine without the relay.
4. **It leaves an installed block in place when the relay is off.** The script checks
   the same rule on every event and does nothing in a few milliseconds without the
   relay. Removing the block each time would make the next relay start miss sessions
   already running. `relay-install.sh --uninstall` removes it.
5. **It touches only its own entries.** They are recognised by `relay-hook.sh` in the
   command. Permissions and other hooks in the file are left as they are, and the
   committed `.claude/settings.json` is never written for this.
6. **The hook can never hold up or fail a session.** It always exits 0, prints nothing,
   runs `async`, and gives up after three seconds.
7. **The framework never restarts a session.** A session reads its hooks when it
   starts, so the installer says to restart running sessions and stops there.

## Mechanisms

| Rule | What makes it mechanical |
|---|---|
| Every project has the hook script | Step 4 of `sync-framework.sh` copies `.claude/hooks/` |
| The hooks are on only where the relay runs | Step 4h of `sync-framework.sh` runs `relay-install.sh`; the template runs it on itself |
| `settings.local.json` is not committed | The managed `.gitignore` block of a tracked parent lists it |
| The token is never copied or shown | The script reads it on each event and passes it to `curl` in a private temp file |

## Honest ceiling

- **Not yet seen working with a live session.** The script and the installer ran against
  a stand-in relay and a scratch project. The relay running on the user's machine on
  2026-12-02 had no `/health` or `/hooks` endpoint, so the installer left the template
  alone. Whether the relay maps events to the right
  terminal, with two sessions in one folder, is the relay's test to pass.
- **Prompts and final replies are sent to the relay.** They can contain secrets. The
  relay's assistant states it keeps them in memory only and only for attached
  terminals; the framework cannot check that.
- **Any process running as the user can read the relay's token.** That is the relay's
  model, not something the framework adds.
- **A session started before the block was written sends nothing** until it restarts.
- **The installer needs `jq`,** as the userlog registration does.

## Alternatives considered

- **The block in `~/.claude/settings.json`, once for the machine.** Simpler, and outside
  what the framework writes: the sync works inside a project. A user may still do it by
  hand; the script is the same.
- **The block in the committed `.claude/settings.json`.** It would reach every machine,
  including ones with no relay.
- **Remove the block whenever the relay is off.** Rejected for the reason in decision 4.
