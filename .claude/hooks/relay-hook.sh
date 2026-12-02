#!/bin/sh
# relay-hook.sh - forward a Claude Code hook event to the VS Code Terminal Relay.
# Contract: ALWAYS exits 0, never prints to stdout, never waits more than ~3 s, no-ops in a few ms
# when the relay is not running. Needs only POSIX sh + curl (+ ps for the PPID walk). No jq.
#
# Hook JSON arrives on stdin and is posted unchanged to POST /hooks. The only additions are an
# X-Relay-Pids header (this script's ancestor PIDs, nearest first) so the relay can find the
# VS Code terminal Claude is running in. The token goes to curl through a private temp file, not argv.

RELAY_DIR="${TERMINAL_RELAY_DIR:-$HOME/.vscode-terminal-relay}"
INFO="$RELAY_DIR/info.json"
TOKEN_FILE="$RELAY_DIR/token"

drain() { cat >/dev/null 2>&1; exit 0; }

# 1. Activation check. info.json exists only while the relay runs; kill -0 weeds out a stale file
#    left by a crash. (Same rule the template uses to decide whether hooks should be installed.)
[ -r "$INFO" ] && [ -r "$TOKEN_FILE" ] || drain
PORT=$(sed -n 's/.*"port"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$INFO" 2>/dev/null | head -n 1)
RPID=$(sed -n 's/.*"pid"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$INFO" 2>/dev/null | head -n 1)
[ -n "$PORT" ] || drain
if [ -n "$RPID" ] && ! kill -0 "$RPID" 2>/dev/null; then drain; fi
command -v curl >/dev/null 2>&1 || drain

# 2. Ancestor PIDs, nearest first (this shell, Claude, its parent shell, ...). Max 12 levels.
PIDS=""
p=$$
i=0
while [ "$i" -lt 12 ] && [ -n "$p" ] && [ "$p" -gt 1 ] 2>/dev/null; do
  PIDS="$PIDS${PIDS:+,}$p"
  p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' ')
  i=$((i + 1))
done

# 3. Token via a mode-600 curl config file (keeps it out of `ps`), removed on exit.
umask 077
CFG=$(mktemp "${TMPDIR:-/tmp}/relay-hook.XXXXXX" 2>/dev/null) || drain
trap 'rm -f "$CFG"' EXIT HUP INT TERM
printf 'header = "Authorization: Bearer %s"\n' "$(tr -d '\r\n ' < "$TOKEN_FILE")" > "$CFG"

# 4. Fire. stdin (the hook JSON) is the request body. Failures are ignored on purpose.
curl -s -o /dev/null --connect-timeout 1 --max-time 3 \
  -K "$CFG" \
  -H 'Content-Type: application/json' \
  -H "X-Relay-Pids: $PIDS" \
  --data-binary @- \
  "http://127.0.0.1:$PORT/hooks" >/dev/null 2>&1

exit 0
