#!/usr/bin/env bash
# relay-install.sh — turn on the VS Code Terminal Relay hooks for one project (FWADR-046).
#
#   .claude/hooks/relay-install.sh [--dry-run] [--uninstall] [project_dir]
#
# When the relay is running on this machine, merges five hook entries that run
# .claude/hooks/relay-hook.sh into the project's .claude/settings.local.json (per machine,
# never committed). When it is not running, changes nothing and leaves an installed block in
# place: the hook script checks the relay itself on every event and does nothing without it.
# Only entries whose command names relay-hook.sh are ever added, replaced or removed.
# Prints one line, or nothing when the relay is off. Always exits 0: it runs inside the session-start sync.

DRY=0; UNINSTALL=0; PROJECT=""
for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1 ;;
    --uninstall) UNINSTALL=1 ;;
    *) PROJECT="$a" ;;
  esac
done
PROJECT="${PROJECT:-${CLAUDE_PROJECT_DIR:-$PWD}}"
SETTINGS="$PROJECT/.claude/settings.local.json"
SCRIPT="$PROJECT/.claude/hooks/relay-hook.sh"
say() { echo "[relay-hooks] $*"; exit 0; }

relay_active() {
  local d="${TERMINAL_RELAY_DIR:-$HOME/.vscode-terminal-relay}" pid
  [[ -r "$d/info.json" && -r "$d/token" ]] || return 1
  pid="$(sed -n 's/.*"pid"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$d/info.json" | head -n 1)"
  [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null
}

installed() { [[ -f "$SETTINGS" ]] && grep -q 'relay-hook\.sh' "$SETTINGS" 2>/dev/null; }

if (( ! UNINSTALL )) && ! relay_active; then
  exit 0  # relay off: say nothing, and leave an installed block in place (it does nothing without the relay)
fi
# A relay older than its hooks endpoint is running: do not turn on hooks it cannot take.
if (( ! UNINSTALL )) && ! installed; then
  port="$(sed -n 's/.*"port"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "${TERMINAL_RELAY_DIR:-$HOME/.vscode-terminal-relay}/info.json" | head -n 1)"
  curl -s --max-time 1 "http://127.0.0.1:${port:-0}/health" 2>/dev/null | grep -q '"hooks"[[:space:]]*:[[:space:]]*true' \
    || say "the relay is running but does not accept hooks (its /health does not say \"hooks\":true); not installed. Update the relay, then start a session again."
fi
command -v jq >/dev/null 2>&1 || say "WARN: jq not found; relay hooks not changed"
(( UNINSTALL )) || [[ -f "$SCRIPT" ]] || say "WARN: $SCRIPT is missing; relay hooks not installed"
if (( UNINSTALL )) && [[ ! -f "$SETTINGS" ]]; then say "not installed; nothing to remove"; fi

have='{}'
[[ -f "$SETTINGS" ]] && have="$(cat "$SETTINGS")"
[[ -n "${have//[[:space:]]/}" ]] || have='{}'
echo "$have" | jq -e 'type == "object"' >/dev/null 2>&1 \
  || say "WARN: .claude/settings.local.json is not a JSON object; relay hooks not changed"

# Drop our own entries, then (unless uninstalling) add the current ones back.
want="$(echo "$have" | jq --argjson add "$(( ! UNINSTALL ))" '
  def ours: (.hooks // []) | any(.[]?; (.command // "") | contains("relay-hook.sh"));
  def entry: { "hooks": [ { "type": "command", "command": "\"$CLAUDE_PROJECT_DIR\"/.claude/hooks/relay-hook.sh", "async": true, "timeout": 5 } ] };
  .hooks = ((.hooks // {}) | with_entries(.value |= map(select(ours | not))))
  | if $add == 1 then
      reduce ("SessionStart", "UserPromptSubmit", "Stop", "SessionEnd") as $e (.; .hooks[$e] = ((.hooks[$e] // []) + [entry]))
      | .hooks.Notification = ((.hooks.Notification // []) + [ { "matcher": "permission_prompt|idle_prompt" } + entry ])
    else
      .hooks |= with_entries(select(.value | length > 0))
      | if (.hooks | length) == 0 then del(.hooks) else . end
    end')" || say "WARN: could not build the hooks block; relay hooks not changed"

if [[ "$(echo "$have" | jq -S .)" == "$(echo "$want" | jq -S .)" ]]; then
  (( UNINSTALL )) && say "not installed; nothing to remove"
  say "unchanged"
fi
what="installed in .claude/settings.local.json"
installed && what="updated in .claude/settings.local.json"
(( UNINSTALL )) && what="removed from .claude/settings.local.json"
(( DRY )) && say "would be $what (dry run)"
mkdir -p "$PROJECT/.claude"
tmp="$(mktemp)"
if echo "$want" | jq . > "$tmp" 2>/dev/null && [[ -s "$tmp" ]]; then
  mv "$tmp" "$SETTINGS"
  chmod +x "$SCRIPT" 2>/dev/null
  say "$what. Restart running Claude sessions in this project: a session reads its hooks when it starts."
fi
rm -f "$tmp"
say "WARN: could not write .claude/settings.local.json; relay hooks not changed"
