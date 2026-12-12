#!/usr/bin/env bash
# FRAMEWORK-OWNED — overwritten on every sync; do not edit (FWADR-014).
#
# configure_paperclip.sh — set up, or bring up to date, everything a project's
# Paperclip board needs outside the board itself (FWADR-043, paperclip-mode.md
# §"What a project does to adopt"). Run from $PROJECT_DIR on the founder's
# machine, with the operator env loaded (claude-env / load-env).
#
#   ./scripts/configure_paperclip.sh             do it; one line per step
#   ./scripts/configure_paperclip.sh --dry-run   say what would change; touch nothing
#   ./scripts/configure_paperclip.sh --status    compare only; exit 1 on any difference
#   --skip-board | --skip-agent-host | --skip-server   leave one part alone
#
# What it sets up:
#   1. The board: `paperclip_company.py status`, and `sync` on drift.
#   2. The agent host: agent_host_reaper.py, its keep file (made empty when
#      missing, never overwritten) and a timer that runs it every
#      REAPER_EVERY_MIN minutes, so the routine keeping waits for nobody's
#      session.
#   3. The Paperclip server: board_meter.py and a timer that runs
#      `--housekeep` every HOUSEKEEP_EVERY_MIN minutes, with a board key in a
#      root-only file on that server.
#
# Variables (environment; the operator .env has the first three already):
#   PAPERCLIP_API_URL, PAPERCLIP_API_KEY, PAPERCLIP_COMPANY   the board
#   PAPERCLIP_AGENT_HOST     ssh target of the agent host, e.g. root@10.0.0.5
#   PAPERCLIP_AGENT_USER     the user runs execute as there (default: paperclip)
#   PAPERCLIP_SERVER_HOST    ssh target of the Paperclip server (housekeeping)
#   PAPERCLIP_HOUSEKEEP_KEY  the board key housekeeping uses (default: PAPERCLIP_API_KEY)
#   PAPERCLIP_HOUSEKEEP_URL  the board's address as the server sees it (default: PAPERCLIP_API_URL)
#   REAPER_MIN_AGE (30)  REAPER_EVERY_MIN (10)  HOUSEKEEP_EVERY_MIN (5)
#   CONFIGURE_SSH            the ssh command (default: ssh -o BatchMode=yes)
#
# It is safe to run again: every step compares before it changes. It adds its
# own scripts and unit files and nothing else on either host: no service is
# restarted but its own timers, and installing the reaper never starts a pass.
# The ssh user must be able to write /usr/local/sbin and /etc/systemd/system.
# No secret is printed. Exit 1 when a step failed or, with --status, differs.

set -euo pipefail

MODE=apply; SKIP_BOARD=0; SKIP_AGENT=0; SKIP_SERVER=0
for a in "$@"; do
  case "$a" in
    --dry-run) MODE=dry ;;
    --status) MODE=status ;;
    --skip-board) SKIP_BOARD=1 ;;
    --skip-agent-host) SKIP_AGENT=1 ;;
    --skip-server) SKIP_SERVER=1 ;;
    -h|--help) sed -n '3,38p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "configure_paperclip: unknown argument $a" >&2; exit 2 ;;
  esac
done

HERE="$(cd "$(dirname "$0")" && pwd)"
SSH=${CONFIGURE_SSH:-ssh -o BatchMode=yes}
AGENT_USER="${PAPERCLIP_AGENT_USER:-paperclip}"
REAPER_MIN_AGE="${REAPER_MIN_AGE:-30}"
REAPER_EVERY_MIN="${REAPER_EVERY_MIN:-10}"
HOUSEKEEP_EVERY_MIN="${HOUSEKEEP_EVERY_MIN:-5}"
DIFFERS=0; FAILED=0
TMP="$(mktemp -d "${TMPDIR:-/tmp}/configure-paperclip.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

say() { printf '%s\n' "$*"; }
need() { [[ -n "${!1:-}" ]] || { echo "configure_paperclip: $1 is not set" >&2; exit 2; }; }
sha() { if command -v sha256sum >/dev/null 2>&1; then sha256sum | cut -d' ' -f1; else shasum -a 256 | cut -d' ' -f1; fi; }

# current <script name> — is this project's copy of a script every project on the server shares the
# framework's current one? Returns 1, with the reason said, when it is known not to be: installing it
# would put an older copy under every other project. Unreachable template: said, and not refused.
FW_RAW="https://raw.githubusercontent.com/${PAPERCLIP_FRAMEWORK_REPO:-draglabs/claude_template_yaml}/${PAPERCLIP_FRAMEWORK_REF:-main}/docs/dev_framework/_stubs/scripts"
current() {
  local name="$1" theirs
  [[ -n "${PAPERCLIP_PACKAGE_DIR:-}" ]] && return 0   # template development: the local copy is the newer one
  if ! curl -fsS -m 20 "$FW_RAW/$name" -o "$TMP/fw-$name" 2>/dev/null; then
    say "  could not check $name against the framework's copy (template not reachable)"; return 0
  fi
  theirs="$(sha < "$TMP/fw-$name")"
  [[ "$theirs" == "$(sha < "$HERE/$name")" ]] && return 0
  say "  NOT INSTALLED: this project's $name is not the framework's current copy, and the server's copy is"
  say "                 shared by every project. Start a session here (the framework sync), then run again."
  FAILED=1; return 1
}

# put <host> <local file> <remote path> <mode> <label> — install when the remote differs. Returns 0
# when the remote was (or would be) changed, 1 when it was already the same.
put() {
  local host="$1" src="$2" dst="$3" mode="$4" label="$5" want have
  want="$(sha < "$src")"
  have="$($SSH "$host" "sha256sum '$dst' 2>/dev/null | cut -d' ' -f1" 2>/dev/null || true)"
  if [[ "$want" == "$have" ]]; then say "  unchanged: $label"; return 1; fi
  DIFFERS=1
  case "$MODE" in
    status) say "  DIFFERS:   $label ($dst on $host)"; return 1 ;;
    dry)    say "  would install: $label ($dst on $host)"; return 0 ;;
  esac
  if $SSH "$host" "umask 077 && cat > '$dst.new' && chmod $mode '$dst.new' && mv '$dst.new' '$dst'" < "$src"; then
    say "  installed: $label"; return 0
  fi
  say "  FAILED:    $label"; FAILED=1; return 1
}

# timer <host> <unit name> — reload when a unit changed, and make sure the timer is on.
timer() {
  local host="$1" unit="$2" changed="$3"
  if [[ "$MODE" != apply ]]; then
    $SSH "$host" "systemctl is-active --quiet '$unit.timer'" 2>/dev/null \
      && say "  unchanged: $unit.timer is on" \
      || { DIFFERS=1; say "  $([[ $MODE == dry ]] && echo 'would turn on:' || echo 'DIFFERS:  ') $unit.timer is not on"; }
    return 0
  fi
  [[ "$changed" == 1 ]] && $SSH "$host" "systemctl daemon-reload"
  if $SSH "$host" "systemctl is-active --quiet '$unit.timer'" 2>/dev/null; then
    say "  unchanged: $unit.timer is on"
  elif $SSH "$host" "systemctl enable --now '$unit.timer'" >/dev/null 2>&1; then
    say "  turned on: $unit.timer"
  else
    say "  FAILED:    turning on $unit.timer"; FAILED=1
  fi
}

# ---- 1. the board ---------------------------------------------------------
if [[ $SKIP_BOARD == 0 ]]; then
  need PAPERCLIP_API_URL; need PAPERCLIP_API_KEY
  say "The board:"
  out="$("$HERE/paperclip_company.py" status 2>&1 || true)"
  if printf '%s\n' "$out" | grep -q '^aligned'; then
    say "  unchanged: agents, routines and labels are aligned"
  elif [[ "$MODE" == apply ]]; then
    if "$HERE/paperclip_company.py" sync >"$TMP/sync.out" 2>&1; then say "  synced: $(tail -1 "$TMP/sync.out")"
    else say "  FAILED:    sync — $(tail -1 "$TMP/sync.out")"; FAILED=1; fi
  else
    DIFFERS=1; say "  $([[ $MODE == dry ]] && echo 'would sync:' || echo 'DIFFERS:  ') $(printf '%s\n' "$out" | grep -m1 '^DRIFT' || printf '%s\n' "$out" | tail -1)"
  fi
fi

# ---- 2. the agent host: the reaper ----------------------------------------
if [[ $SKIP_AGENT == 0 ]]; then
  need PAPERCLIP_AGENT_HOST
  H="$PAPERCLIP_AGENT_HOST"; U=agent-run-reaper
  say "The agent host ($H):"
  cat > "$TMP/$U.service" <<EOF
[Unit]
Description=End what dead agent runs left behind (dev framework, FWADR-043)

[Service]
Type=oneshot
ExecStart=/usr/bin/env python3 /usr/local/sbin/agent_host_reaper.py --user $AGENT_USER --min-age $REAPER_MIN_AGE --kill
EOF
  cat > "$TMP/$U.timer" <<EOF
[Unit]
Description=Every $REAPER_EVERY_MIN minutes: end what dead agent runs left behind

[Timer]
OnCalendar=*:0/$REAPER_EVERY_MIN
AccuracySec=30s

[Install]
WantedBy=timers.target
EOF
  ch=0
  current agent_host_reaper.py && { put "$H" "$HERE/agent_host_reaper.py" /usr/local/sbin/agent_host_reaper.py 755 "agent_host_reaper.py" || true; }
  put "$H" "$TMP/$U.service" "/etc/systemd/system/$U.service" 644 "$U.service" && ch=1
  put "$H" "$TMP/$U.timer" "/etc/systemd/system/$U.timer" 644 "$U.timer" && ch=1
  if $SSH "$H" "test -e /etc/agent_host_reaper.keep" 2>/dev/null; then
    say "  unchanged: /etc/agent_host_reaper.keep ($($SSH "$H" "grep -cv '^\s*\(#\|$\)' /etc/agent_host_reaper.keep; true" 2>/dev/null) pattern(s), left as it is)"
  elif [[ "$MODE" == apply ]]; then
    $SSH "$H" "printf '# One regular expression a line: command lines the reaper never ends.\n' > /etc/agent_host_reaper.keep" \
      && say "  created:   /etc/agent_host_reaper.keep (empty)" || { say "  FAILED:    /etc/agent_host_reaper.keep"; FAILED=1; }
  else
    DIFFERS=1; say "  $([[ $MODE == dry ]] && echo 'would create:' || echo 'DIFFERS:  ') /etc/agent_host_reaper.keep is missing"
  fi
  timer "$H" "$U" "$ch"
  say "  now: $($SSH "$H" "python3 /usr/local/sbin/agent_host_reaper.py --user $AGENT_USER --min-age $REAPER_MIN_AGE 2>&1 | head -1" 2>/dev/null || echo 'the reaper could not be run')"
fi

# ---- 3. the Paperclip server: housekeeping --------------------------------
if [[ $SKIP_SERVER == 0 ]]; then
  need PAPERCLIP_SERVER_HOST; need PAPERCLIP_COMPANY; need PAPERCLIP_API_URL; need PAPERCLIP_API_KEY
  H="$PAPERCLIP_SERVER_HOST"
  slug="$(printf '%s' "$PAPERCLIP_COMPANY" | tr '[:upper:]' '[:lower:]' | tr -c 'a-z0-9' '-' | sed 's/-*$//')"
  U="paperclip-housekeep-$slug"
  say "The Paperclip server ($H), company $PAPERCLIP_COMPANY:"
  ( umask 077
    printf 'PAPERCLIP_API_URL=%s\nPAPERCLIP_API_KEY=%s\nPAPERCLIP_COMPANY=%s\n' \
      "${PAPERCLIP_HOUSEKEEP_URL:-$PAPERCLIP_API_URL}" "${PAPERCLIP_HOUSEKEEP_KEY:-$PAPERCLIP_API_KEY}" "$PAPERCLIP_COMPANY" > "$TMP/$U.env"
    printf 'PAPERCLIP_PLANNING_REPO=%s\nGIT_HOST=%s\nGIT_HOST_URL=%s\n' \
      "${PAPERCLIP_PLANNING_REPO:-}" "${GIT_HOST:-}" "${GIT_HOST_URL:-}" >> "$TMP/$U.env" )
  cat > "$TMP/$U.service" <<EOF
[Unit]
Description=Keep the $PAPERCLIP_COMPANY board's queue moving (dev framework, FWADR-043)

[Service]
Type=oneshot
DynamicUser=yes
EnvironmentFile=/etc/$U.env
ExecStart=/usr/bin/env python3 /usr/local/sbin/board_meter.py --housekeep
EOF
  cat > "$TMP/$U.timer" <<EOF
[Unit]
Description=Every $HOUSEKEEP_EVERY_MIN minutes: keep the $PAPERCLIP_COMPANY board's queue moving

[Timer]
OnCalendar=*:0/$HOUSEKEEP_EVERY_MIN
AccuracySec=30s

[Install]
WantedBy=timers.target
EOF
  # An agent's key may not read the tags or the agents' files: the server keeps the agents current.
  Y="paperclip-sync-$slug"
  cat > "$TMP/$Y.service" <<EOF
[Unit]
Description=Keep the $PAPERCLIP_COMPANY agents at the framework's main (dev framework, FWADR-043)

[Service]
Type=oneshot
DynamicUser=yes
EnvironmentFile=/etc/$U.env
ExecStart=/bin/sh -c 'python3 /usr/local/sbin/paperclip_company.py status || python3 /usr/local/sbin/paperclip_company.py sync'
EOF
  cat > "$TMP/$Y.timer" <<EOF
[Unit]
Description=Hourly: keep the $PAPERCLIP_COMPANY agents at the framework's main

[Timer]
OnCalendar=*:50
AccuracySec=30s

[Install]
WantedBy=timers.target
EOF
  ch=0
  current board_meter.py && { put "$H" "$HERE/board_meter.py" /usr/local/sbin/board_meter.py 755 "board_meter.py" || true; }
  put "$H" "$HERE/paperclip_company.py" /usr/local/sbin/paperclip_company.py 755 "paperclip_company.py" || true
  ych=0
  put "$H" "$TMP/$Y.service" "/etc/systemd/system/$Y.service" 644 "$Y.service" && ych=1
  put "$H" "$TMP/$Y.timer" "/etc/systemd/system/$Y.timer" 644 "$Y.timer" && ych=1
  put "$H" "$TMP/$U.env" "/etc/$U.env" 600 "the board key for housekeeping (/etc/$U.env, root only)" || true
  put "$H" "$TMP/$U.service" "/etc/systemd/system/$U.service" 644 "$U.service" && ch=1
  put "$H" "$TMP/$U.timer" "/etc/systemd/system/$U.timer" 644 "$U.timer" && ch=1
  timer "$H" "$U" "$ch"
  timer "$H" "$Y" "$ych"
fi

# ---- the stamp the session-start sync reads -------------------------------
if [[ "$MODE" == apply && $FAILED == 0 && $SKIP_AGENT == 0 && $SKIP_SERVER == 0 ]]; then
  cat "$HERE/agent_host_reaper.py" "$HERE/board_meter.py" | sha > "$HERE/../.paperclip_configured"
fi

if [[ $FAILED == 1 ]]; then say "configure_paperclip: a step FAILED"; exit 1; fi
if [[ "$MODE" == status && $DIFFERS == 1 ]]; then say "configure_paperclip: not up to date; run it without --status"; exit 1; fi
say "configure_paperclip: $([[ $MODE == apply ]] && echo done || { [[ $DIFFERS == 1 ]] && echo 'changes pending' || echo 'up to date'; })"
