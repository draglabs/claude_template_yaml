#!/usr/bin/env bash
# check-touches.sh — mechanical scope check, run by the Refactor Developer
# after a W-item has merged.
# FRAMEWORK-OWNED — overwritten on every sync; do not edit (FWADR-014).
#
# Reads the `touches:` list from a W-item file's YAML frontmatter, runs
# `git diff --name-only` against the point where the branch left <base-ref>,
# and emits any modified file that is not in the touches list. An entry
# ending in "/" is a directory and covers every file under it.
#
# Usage:
#   check-touches.sh <w-item-file> <base-ref>
#
# Example (Refactor Developer in its own worktree, cut from main after the
# item's merge, before it changes anything; <merge-sha> is the item's merge
# commit, so <merge-sha>^1 is where main stood before the item landed):
#   cd /tmp/worktrees/myproj/w-a1-refactor
#   /path/to/scripts/check-touches.sh \
#     docs/execution-plans/exec-phase-1/w-a1.md \
#     <merge-sha>^1
#
# Exit codes:
#   0 — every modified file is within `touches`.
#   1 — at least one modified file is out of scope. Out-of-scope file paths
#       are written to stdout, one per line.
#   2 — usage error, missing file, or no YAML frontmatter / no `touches`
#       field. The Refactor Developer judges scope by hand in this case.
#
# Canonical doctrine: docs/dev_framework/adrs/fwadr-020-yaml-frontmatter-w-items.md

set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "usage: check-touches.sh <w-item-file> <base-ref>" >&2
  exit 2
fi

WITEM_FILE="$1"
BASE_REF="$2"

if [[ ! -f "$WITEM_FILE" ]]; then
  echo "check-touches: W-item file not found: $WITEM_FILE" >&2
  exit 2
fi

# Extract the `touches:` list from YAML frontmatter using ruby
# (already used elsewhere in framework stubs — no extra dependency).
TOUCHES_LIST="$(ruby -e '
  require "yaml"
  content = File.read(ARGV[0])
  m = content.match(/\A---\n(.+?)\n---\n/m)
  unless m
    warn "check-touches: no YAML frontmatter in #{ARGV[0]}"
    exit 2
  end
  data = YAML.safe_load(m[1])
  unless data.is_a?(Hash)
    warn "check-touches: frontmatter is not a YAML mapping in #{ARGV[0]}"
    exit 2
  end
  touches = data["touches"]
  unless touches.is_a?(Array) && !touches.empty?
    warn "check-touches: missing or empty touches list in #{ARGV[0]}"
    exit 2
  end
  puts touches.join("\n")
' "$WITEM_FILE")" || exit 2

# Get the list of files changed vs the base ref.
# A base ref that does not resolve (e.g. a deleted origin/dev) must fail loudly — an empty diff would read as "all in scope".
if ! git rev-parse --verify -q "$BASE_REF^{commit}" >/dev/null; then
  echo "check-touches: base ref '$BASE_REF' does not resolve — fetch, or pass the right ref" >&2
  exit 2
fi
# Compared with where the branch left the base, so commits the base gained since are not counted.
MERGE_BASE="$(git merge-base "$BASE_REF" HEAD)" || { echo "check-touches: no common ancestor with '$BASE_REF'" >&2; exit 2; }
CHANGED="$(git diff --name-only "$MERGE_BASE")"

if [[ -z "$CHANGED" ]]; then
  # No changes — trivially in-scope.
  exit 0
fi

# Find changed files that are NOT in the touches list.
OUT_OF_SCOPE=""
while IFS= read -r changed_file; do
  [[ -z "$changed_file" ]] && continue
  in_scope=0
  while IFS= read -r touch_file; do
    [[ -z "$touch_file" ]] && continue
    if [[ "$changed_file" == "$touch_file" ]] || [[ "$touch_file" == */ && "$changed_file" == "$touch_file"* ]]; then
      in_scope=1
      break
    fi
  done <<< "$TOUCHES_LIST"
  if [[ "$in_scope" -eq 0 ]]; then
    OUT_OF_SCOPE+="$changed_file"$'\n'
  fi
done <<< "$CHANGED"

if [[ -n "$OUT_OF_SCOPE" ]]; then
  printf "%s" "$OUT_OF_SCOPE"
  exit 1
fi

exit 0
